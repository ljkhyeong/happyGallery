"""SMTP·Telegram 장애 알림과 Alertmanager Secret을 생성한다. 비밀값은 출력하지 않는다."""
import http.client
import json
import os
from pathlib import Path
import re
import smtplib
import ssl
import sys
from email.message import EmailMessage
from email.utils import formatdate
from urllib.parse import urlsplit
from ops_common import documents, time_limit

SECRET_PATH = '/etc/alertmanager/secrets'
EMAIL = re.compile(r'[A-Za-z0-9._%+\-]+@[A-Za-z0-9](?:[A-Za-z0-9.\-]*[A-Za-z0-9])?\.[A-Za-z]{2,}')


class ConfigError(ValueError):
    pass


def private_contents(path):
    path = Path(path)
    if not path.is_file() or path.stat().st_mode & 0o077:
        raise ConfigError('입력 파일은 일반 파일이며 권한이 600이어야 합니다.')
    return path.read_bytes().decode('utf-8')


def parse_env(contents):
    values = {}
    for number, line in enumerate(contents.splitlines(keepends=True), 1):
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        match = re.fullmatch(r'([A-Z][A-Z0-9_]*)=([^\r\n]*)\n?', line)
        if not match:
            raise ConfigError(f'환경 파일 {number}행 형식이 올바르지 않습니다.')
        key, value = match.groups()
        if key in values:
            raise ConfigError(f'중복된 환경 변수: {key}')
        values[key] = value
    return values


def required(values, key):
    value = values.get(key)
    if not value:
        raise ConfigError(f'{key} 값이 필요합니다.')
    return value


def email_address(values, key):
    value = required(values, key)
    if not EMAIL.fullmatch(value):
        raise ConfigError(f'{key}에는 따옴표 없이 이메일 주소 한 개를 입력하세요.')
    return value


def alert_settings(path):
    values = parse_env(private_contents(path))
    provider = values.get('ALERT_PROVIDER', 'smtp')
    keys = {'smtp': {'ALERT_PROVIDER', 'ALERT_EMAIL_TO'}, 'telegram': {'ALERT_PROVIDER', 'TELEGRAM_BOT_TOKEN', 'TELEGRAM_CHAT_ID'}}
    if provider not in keys:
        raise ConfigError('ALERT_PROVIDER는 smtp 또는 telegram이어야 합니다.')
    if values.keys() - keys[provider]:
        raise ConfigError('알림 환경 파일의 허용되지 않은 키: ' + ', '.join(sorted(values.keys() - keys[provider])))
    return values


def telegram_settings(values):
    token, chat = required(values, 'TELEGRAM_BOT_TOKEN'), required(values, 'TELEGRAM_CHAT_ID')
    if not re.fullmatch('[0-9]+:[A-Za-z0-9_-]+', token):
        raise ConfigError('TELEGRAM_BOT_TOKEN 형식이 올바르지 않습니다.')
    if not re.fullmatch('-?[1-9][0-9]*', chat) or not -(2**63) <= int(chat) < 2**63:
        raise ConfigError('TELEGRAM_CHAT_ID에는 0이 아닌 정수 채팅 ID를 입력하세요.')
    return {'token': token, 'chat_id': int(chat)}


def smtp_settings(app_file, alert_file):
    alerts, app = alert_settings(alert_file), parse_env(private_contents(app_file))
    if app.get('EMAIL_VERIFICATION_PROVIDER', 'smtp') != 'smtp':
        raise ConfigError('장애 메일에는 EMAIL_VERIFICATION_PROVIDER=smtp가 필요합니다.')
    if app.get('EMAIL_VERIFICATION_STARTTLS_ENABLED', 'true') != 'true' or app.get('EMAIL_VERIFICATION_SSL_ENABLED', 'false') != 'false':
        raise ConfigError('장애 메일에는 STARTTLS=true, SSL=false가 필요합니다.')
    host, port = required(app, 'EMAIL_VERIFICATION_SMTP_HOST'), app.get('EMAIL_VERIFICATION_SMTP_PORT', '587')
    if not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9.\-]*[A-Za-z0-9])?', host):
        raise ConfigError('SMTP 호스트에는 DNS 이름을 입력하세요.')
    if port not in ('25', '587', '2587'):
        raise ConfigError('STARTTLS SMTP 포트는 25, 587, 2587 중 하나여야 합니다.')
    return {'host': host, 'port': int(port), 'from': email_address(app, 'EMAIL_VERIFICATION_FROM'),
            'to': email_address(alerts, 'ALERT_EMAIL_TO'), 'username': required(app, 'EMAIL_VERIFICATION_SMTP_USERNAME'),
            'password': required(app, 'EMAIL_VERIFICATION_SMTP_PASSWORD')}


def configure_receivers(config, channel, delivery):
    for route in [config['route'], *config['route']['routes']]:
        route['receiver'] = route['receiver'].replace('webhook-', channel + '-', 1)
    for receiver in config['receivers']:
        receiver['name'] = receiver['name'].replace('webhook-', channel + '-', 1)
        receiver.pop('webhook_configs', None)
        receiver[channel + '_configs'] = [delivery]


def render(app_file, alert_file, output):
    config = documents(Path(__file__).parent.parent / 'alertmanager.yml')[0]
    content = private_contents(alert_file)
    files = {}
    if content.startswith('https://'):
        url = content.strip()
        uri = urlsplit(url)
        if uri.scheme != 'https' or not uri.hostname or re.search(r'\s', url) or uri.username or uri.password or uri.fragment or 'example.com' in url:
            raise ConfigError('웹훅 파일에는 실제 HTTPS URL 한 줄만 입력하세요.')
        files['webhook-url'] = url
    else:
        alerts = alert_settings(alert_file)
        if alerts.get('ALERT_PROVIDER') == 'telegram':
            settings = telegram_settings(alerts)
            configure_receivers(config, 'telegram', {'api_url': 'https://api.telegram.org',
                'bot_token_file': SECRET_PATH + '/telegram-bot-token', 'chat_id': settings['chat_id'], 'parse_mode': '',
                'send_resolved': True, 'http_config': {'follow_redirects': False},
                'message': 'happyGallery {{ if eq .Status "firing" }}경보{{ else }}복구{{ end }}\n{{ range .Alerts }}{{ .Labels.alertname }} ({{ .Labels.severity }})\n{{ .Annotations.summary }}\n{{ end }}'})
            files['telegram-bot-token'] = settings['token']
        else:
            settings = smtp_settings(app_file, alert_file)
            config['global'].update({'smtp_smarthost': f'{settings["host"]}:{settings["port"]}', 'smtp_from': settings['from'],
                'smtp_auth_username': settings['username'], 'smtp_auth_password_file': SECRET_PATH + '/smtp-password', 'smtp_require_tls': True,
                'smtp_tls_config': {'server_name': settings['host'], 'min_version': 'TLS12'}})
            configure_receivers(config, 'email', {'to': settings['to'], 'send_resolved': True})
            files['smtp-password'] = settings['password']
    files['alertmanager.yml'] = json.dumps(config, ensure_ascii=False, indent=2) + '\n'
    output = Path(output)
    if not output.is_dir() or output.stat().st_mode & 0o077 or any(output.iterdir()):
        raise ConfigError('출력 디렉터리는 비어 있고 권한이 700이어야 합니다.')
    for name, value in files.items():
        descriptor = os.open(output / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, 'w') as stream:
            stream.write(value)


def send_telegram(settings, text):
    if not 1 <= len(text) <= 4096:
        raise ConfigError('Telegram 알림 본문은 1~4,096자여야 합니다.')
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    client = http.client.HTTPSConnection('api.telegram.org', timeout=10, context=context)
    try:
        with time_limit(20):
            telegram_exchange(client, settings, text)
    finally:
        client.close()


def telegram_exchange(client, settings, text):
    client.request('POST', '/bot' + settings['token'] + '/sendMessage',
                   json.dumps({'chat_id': settings['chat_id'], 'text': text, 'allow_paid_broadcast': False}).encode(),
                   {'Content-Type': 'application/json'})
    response = client.getresponse()
    body = response.read(1024 * 1024 + 1)
    if len(body) > 1024 * 1024 or response.status != 200 or json.loads(body).get('ok') is not True:
        raise ConfigError('Telegram이 알림을 접수하지 않았습니다. 봇 권한·채팅 ID·요청 제한을 확인하세요.')


def send_email(app_file, alert_file, subject, body):
    settings = smtp_settings(app_file, alert_file)
    if re.search('[\r\n]', subject):
        raise ConfigError('메일 제목에 줄바꿈을 넣을 수 없습니다.')
    message = EmailMessage()
    for key, value in {'From': settings['from'], 'To': settings['to'], 'Date': formatdate(localtime=True), 'Subject': subject}.items():
        message[key] = value
    message.set_content(body, charset='utf-8', cte='base64')
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    with time_limit(20), smtplib.SMTP(settings['host'], settings['port'], timeout=10, local_hostname='happy-gallery.com') as client:
        client.starttls(context=context)
        # 기존 제공자와 동일하게 STARTTLS 뒤 SMTP AUTH PLAIN을 사용한다.
        client.auth('PLAIN', lambda challenge=None: '\0' + settings['username'] + '\0' + settings['password'])
        client.send_message(message)


def send_notification(app_file, alert_file, subject, body):
    alerts = alert_settings(alert_file)
    if alerts.get('ALERT_PROVIDER') == 'telegram':
        send_telegram(telegram_settings(alerts), subject + '\n' + body)
    else:
        send_email(app_file, alert_file, subject, body)


if __name__ == '__main__':
    try:
        command, *args = sys.argv[1:]
        if command == 'render' and len(args) == 3:
            render(*args)
        elif command == 'send' and len(args) == 4:
            send_notification(*args)
            print('장애 알림을 발송 서비스에 접수했습니다. 수신 채널에서 도착을 확인하세요.')
        else:
            raise ConfigError('render <app.env> <알림 설정> <빈 출력 폴더> 또는 send <app.env> <알림 설정> <제목> <본문>을 지정하세요.')
    except ConfigError as error:
        sys.exit(f'오류: {error}')
    except Exception as error:
        sys.exit(f'알림 설정/전송 실패: {type(error).__name__} (자격 증명과 서버 응답은 출력하지 않습니다.)')
