#!/usr/bin/env bash
# 표준 입력으로 받은 gzip 덤프를 새 격리 컨테이너에서만 검사한다.
set -Eeuo pipefail
[[ $# == 0 && ! -t 0 ]] || { echo 'gzip MySQL 덤프를 표준 입력으로 연결하세요.' >&2; exit 2; }
container=$(docker run -d --network none --tmpfs /var/lib/mysql:rw,nosuid,size=2g \
    --env MYSQL_ALLOW_EMPTY_PASSWORD=yes mysql:8.4 --skip-networking --event-scheduler=OFF)
trap 'docker rm -fv "$container" >/dev/null' EXIT
# 초기화 중 임시 mysqld가 아닌 최종 PID 1이 준비될 때까지 기다린다.
for ((attempt=0; attempt<90; attempt++)); do
    if docker exec "$container" sh -ec 'test "$(cat /proc/1/comm)" = mysqld && mysqladmin ping -uroot --silent' >/dev/null 2>&1; then
        break
    fi
    sleep 1
done
((attempt < 90)) || { echo '격리 MySQL 기동 실패' >&2; exit 1; }
gzip -dc | docker exec -i "$container" mysql --binary-mode -uroot
docker exec "$container" mysqlcheck -uroot --check happygallery
versions=$(docker exec "$container" mysql -uroot -N -B happygallery -e \
    'SELECT COUNT(*) FROM flyway_schema_history WHERE success = 1 AND version IS NOT NULL')
[[ $versions =~ ^[1-9][0-9]*$ ]] || { echo '복원된 Flyway 이력이 없습니다.' >&2; exit 1; }
echo "격리 복원 및 테이블 검사 완료. 적용된 migration 수 $versions"
