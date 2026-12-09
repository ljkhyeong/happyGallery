# frozen_string_literal: true

require 'minitest/autorun'
require 'fileutils'
require 'json'
require 'open3'
require 'tmpdir'

class CdTest < Minitest::Test
  SCRIPTS = File.expand_path('..', __dir__)
  SHA = 'a' * 40
  DIGEST = "sha256:#{'b' * 64}"
  LOCAL_DIGEST = "sha256:#{'c' * 64}"

  def setup
    @dir = Dir.mktmpdir('happygallery-cd-test')
    @scripts = File.join(@dir, 'deploy/k3s/scripts')
    @bin = File.join(@dir, 'bin')
    FileUtils.mkdir_p([@scripts, @bin])
    %w[common.sh ci-deploy-ssh.sh ci-images.sh verify-app-image.sh accept-cd-ssh.sh deploy-registry-images.sh update-release-images.rb].each do |name|
      FileUtils.cp(File.join(SCRIPTS, name), @scripts)
    end
    @log = File.join(@dir, 'calls')
    @env = { 'PATH' => "#{@bin}:#{ENV.fetch('PATH')}", 'HOME' => @dir, 'HG_CD_LOG' => @log,
             'HG_CD_SHA' => SHA, 'HG_CD_DIGEST' => DIGEST, 'GITHUB_SHA' => SHA,
             'GITHUB_REPOSITORY' => 'ljkhyeong/happyGallery', 'GITHUB_REF' => 'refs/heads/main',
             'CD_HOST' => 'example.test', 'CD_PORT' => '22222', 'CD_USER' => 'ronaldo',
             'APP_REGISTRY_DIGEST' => DIGEST, 'FRONTEND_REGISTRY_DIGEST' => DIGEST,
             'CD_SSH_PRIVATE_KEY' => 'private fixture', 'CD_SSH_KNOWN_HOSTS' => 'pinned host fixture' }
    executable(@bin, 'flock', <<~'RUBY')
      File.open(ENV['HG_FLOCK_LOG'], 'a') { |f| f.puts ARGV.join(' ') } if ENV['HG_FLOCK_LOG']
      exit Integer(ENV.fetch(ARGV.first == '-n' ? 'HG_FLOCK_TRY_EXIT' : 'HG_FLOCK_WAIT_EXIT', '0'))
    RUBY
    executable(@bin, 'git', <<~'RUBY')
      case ARGV.join(' ')
      when /remote get-url/ then puts 'https://github.com/ljkhyeong/happyGallery.git'
      when /rev-parse/ then puts ENV.fetch('HG_CD_SHA')
      when /status/ then puts ' M unexpected' if ENV['HG_CD_DIRTY']
      end
    RUBY
    executable(@bin, 'ssh', <<~'RUBY')
      key = ARGV.fetch(ARGV.index('-i') + 1)
      abort 'key permissions' unless File.stat(key).mode & 0o777 == 0o600
      abort 'key leaked in child env' if ENV['CD_SSH_PRIVATE_KEY']
      record(ARGV + [File.dirname(key)])
      exit Integer(ENV.fetch('HG_CD_SSH_EXIT', '0'))
    RUBY
    executable(@bin, 'docker', <<~'RUBY')
      record(ARGV)
      # 실제 Docker처럼 DOCKER_CONFIG(없으면 ~/.docker)의 설정에서 저장된 로그인과 연결할 데몬을 정한다.
      config_path = File.join(ENV['DOCKER_CONFIG'] || File.join(ENV.fetch('HOME'), '.docker'), 'config.json')
      config = File.exist?(config_path) ? JSON.parse(File.read(config_path)) : {}
      daemon = ENV['DOCKER_HOST'] || (config['currentContext'] == 'server' ? 'unix:///run/server.sock' : 'unix:///var/run/docker.sock')
      File.open(ENV['HG_CD_DAEMON_LOG'], 'a') { |f| f.puts "#{ARGV.first} #{daemon}" } if ENV['HG_CD_DAEMON_LOG']
      abort 'injected pull failure' if ARGV.first == 'pull' && ENV['HG_CD_PULL_FAIL']
      # 공개 패키지여도 만료된 로그인을 함께 보내면 GHCR은 거부한다.
      abort 'Error response from daemon: error from registry: denied' if ARGV.first == 'pull' && config.dig('auths', 'ghcr.io')
      if ARGV.first(2) == %w[context inspect]
        puts daemon
      elsif ARGV.first == 'login'
        abort 'missing token stdin' if STDIN.read.empty?
      elsif ARGV.first(2) == %w[image inspect]
        if ARGV.include?('--format')
          puts JSON.generate([ARGV[2].split(':').first + '@' + ENV.fetch('HG_CD_DIGEST')])
        else
          puts JSON.generate([{ 'Architecture' => ENV.fetch('HG_CD_ARCH', 'amd64'), 'Os' => 'linux',
                                'RepoDigests' => [ENV.fetch('HG_CD_REF', ARGV[2])], 'Config' => { 'Labels' => {
                                  'org.opencontainers.image.revision' => ENV.fetch('HG_CD_LABEL', ENV.fetch('HG_CD_SHA')),
                                  'org.opencontainers.image.source' => 'https://github.com/ljkhyeong/happyGallery' } } }])
        end
      end
    RUBY
  end

  def teardown
    FileUtils.remove_entry(@dir)
  end

  def executable(root, name, body)
    File.write(File.join(root, name), <<~RUBY)
      #!/usr/bin/env ruby
      require 'json'
      def record(args)
        File.open(ENV.fetch('HG_CD_LOG'), 'a') { |f| f.puts JSON.generate([File.basename($0), *args]) }
      end
      #{body}
    RUBY
    File.chmod(0o700, File.join(root, name))
  end

  def run_script(name, *args)
    Open3.capture3(@env, 'bash', File.join(@scripts, name), *args)
  end

  def calls
    File.exist?(@log) ? File.readlines(@log).map { |line| JSON.parse(line) } : []
  end

  def test_ssh_pins_host_and_cleans_temporary_private_key_on_failure
    @env['HG_CD_SSH_EXIT'] = '255'
    _out, _error, status = run_script('ci-deploy-ssh.sh')
    assert_equal 255, status.exitstatus
    args = calls.fetch(0)
    assert_includes args, 'StrictHostKeyChecking=yes'
    assert_includes args, "deploy #{SHA} #{DIGEST} #{DIGEST}"
    refute File.exist?(args.last)
  end

  def test_invalid_revision_never_opens_ssh
    @env['GITHUB_SHA'] = "#{SHA}; touch /tmp/unwanted"
    _out, _error, status = run_script('ci-deploy-ssh.sh')
    refute status.success?
    assert_empty calls
  end

  def test_gateway_rejects_arbitrary_commands_and_stale_main
    ['bash', "deploy #{SHA} #{DIGEST} #{DIGEST}; id", "deploy #{'d' * 40} #{DIGEST} #{DIGEST}"].each do |command|
      @env['SSH_ORIGINAL_COMMAND'] = command
      _out, _error, status = run_script('accept-cd-ssh.sh')
      refute status.success?
    end
    assert_empty calls
  end

  def test_gateway_accepts_exact_main_without_changing_manual_checkout
    checkout = File.join(@dir, '.local/state/happygallery/cd/source')
    target = File.join(checkout, 'deploy/k3s/scripts')
    FileUtils.mkdir_p(target)
    File.write(File.join(target, 'deploy-registry-images.sh'), 'printf "%s\n" "$@"')
    @env['SSH_ORIGINAL_COMMAND'] = "deploy #{SHA} #{DIGEST} #{DIGEST}"
    out, error, status = run_script('accept-cd-ssh.sh')
    assert status.success?, error
    assert_equal ['/etc/happygallery/release.env', SHA, DIGEST, DIGEST], out.lines.map(&:strip)
  end

  def test_gateway_waits_for_running_cd_instead_of_failing_immediately
    checkout = File.join(@dir, '.local/state/happygallery/cd/source/deploy/k3s/scripts')
    FileUtils.mkdir_p(checkout)
    File.write(File.join(checkout, 'deploy-registry-images.sh'), 'echo deployed')
    @env['SSH_ORIGINAL_COMMAND'] = "deploy #{SHA} #{DIGEST} #{DIGEST}"
    @env['HG_FLOCK_TRY_EXIT'] = '1'
    @env['HG_FLOCK_LOG'] = File.join(@dir, 'flock.log')

    out, error, status = run_script('accept-cd-ssh.sh')
    assert status.success?, error
    assert_includes error, '끝나기를 기다립니다'
    assert_equal "deployed\n", out
    assert_equal ["-n 9\n", "-w 900 9\n"], File.readlines(@env['HG_FLOCK_LOG'])

    @env['HG_FLOCK_WAIT_EXIT'] = '1'
    out, error, status = run_script('accept-cd-ssh.sh')
    refute status.success?
    assert_includes error, '15분 넘게 실행 중'
    assert_empty out
  end

  def test_publish_emits_registry_digest_outputs_after_both_pushes
    @env.merge!('GHCR_TOKEN' => 'token fixture', 'GITHUB_ACTOR' => 'ljkhyeong', 'GITHUB_OUTPUT' => File.join(@dir, 'output'))
    _out, error, status = run_script('ci-images.sh', 'publish')
    assert status.success?, error
    assert_equal "app_digest=#{DIGEST}\nfrontend_digest=#{DIGEST}\n", File.read(@env['GITHUB_OUTPUT'])
    assert_equal 2, calls.count { |call| call[1] == 'push' }
  end

  def test_non_main_cannot_publish
    @env['GITHUB_REF'] = 'refs/pull/1/merge'
    _out, _error, status = run_script('ci-images.sh', 'publish')
    refute status.success?
    assert_empty calls
  end

  def prepare_jar
    jar = File.join(@dir, 'bootstrap/build/libs/happygallery-app.jar')
    FileUtils.mkdir_p(File.dirname(jar))
    File.write(jar, '검증된 JAR fixture')
  end

  def test_candidate_uses_production_arguments_and_checks_app_without_publishing
    prepare_jar
    @env.merge!('GITHUB_REF' => 'refs/heads/codex/work-security',
                'VITE_TOSS_CLIENT_KEY' => 'live_ck_fixture', 'VITE_SENTRY_DSN' => 'https://sentry.example',
                'VITE_SENTRY_TRACES_SAMPLE_RATE' => '0.25')
    _out, error, status = run_script('ci-images.sh', 'build', 'candidate')
    assert status.success?, error
    builds = calls.select { |call| call[1] == 'build' }
    assert_equal 2, builds.size
    assert builds.all? { |call| call.include?('linux/amd64') && call.include?("org.opencontainers.image.revision=#{SHA}") }
    assert_includes builds.last, 'VITE_TOSS_CLIENT_KEY=live_ck_fixture'
    assert_includes builds.last, 'VITE_SENTRY_DSN=https://sentry.example'
    assert_includes builds.last, 'VITE_SENTRY_ENVIRONMENT=production'
    assert_includes builds.last, "VITE_SENTRY_RELEASE=happygallery@#{SHA}"
    assert_includes builds.last, 'VITE_SENTRY_TRACES_SAMPLE_RATE=0.25'
    assert calls.any? { |call| call[1] == 'run' && call.include?('happygallery-app:candidate') }
    refute calls.any? { |call| %w[login push].include?(call[1]) }
  end

  def test_pr_images_use_test_settings_even_when_production_variables_exist
    prepare_jar
    @env.merge!('GITHUB_REF' => 'refs/pull/1/merge',
                'VITE_TOSS_CLIENT_KEY' => 'live_ck_fixture', 'VITE_SENTRY_DSN' => 'https://sentry.example')
    _out, error, status = run_script('ci-images.sh', 'build', 'ci')
    assert status.success?, error
    frontend = calls.select { |call| call[1] == 'build' }.last
    assert_includes frontend, 'VITE_TOSS_CLIENT_KEY=test_ck_ci'
    assert_includes frontend, 'VITE_SENTRY_DSN='
    assert_includes frontend, 'VITE_SENTRY_TRACES_SAMPLE_RATE=0'
    refute calls.any? { |call| %w[login push].include?(call[1]) }
  end

  def test_candidate_requires_production_key_before_docker
    prepare_jar
    _out, error, status = run_script('ci-images.sh', 'build', 'candidate')
    refute status.success?
    assert_includes error, 'PRODUCTION_TOSS_CLIENT_KEY'
    assert_empty calls
  end

  def test_non_main_cannot_build_publishable_production_tag
    prepare_jar
    @env['GITHUB_REF'] = 'refs/pull/1/merge'
    _out, _error, status = run_script('ci-images.sh', 'build')
    refute status.success?
    assert_empty calls
  end

  def prepare_registry
    # 백업 자체의 다운로드·무결성 검사는 rclone-backup-test에서 실제 스크립트로 검증한다.
    File.open(File.join(@scripts, 'common.sh'), 'a') { |f| f.puts "\nverify_recovery_bundle_files() { test -f \"$1\"; }" }
    bundle = File.join(@dir, 'bundle.env')
    File.write(bundle, '')
    File.write(File.join(@scripts, 'prepare-cd-backup.sh'), "printf '%s\\n' '#{bundle}'\n")
    executable(@scripts, 'verify-app-image.sh', 'record(ARGV)')
    executable(@scripts, 'deploy.sh', <<~'RUBY')
      record(ARGV)
      if ENV['HAPPYGALLERY_ONLINE_BACKUP_BOOTSTRAP'] == 'true'
        abort 'missing verified backup' unless File.file?(ENV.fetch('VERIFIED_RECOVERY_BUNDLE_OVERRIDE'))
      end
    RUBY
    @release = File.join(@dir, 'release.env')
    File.write(@release, "PUBLIC_HOST=happy-gallery.com\n")
    File.chmod(0o600, @release)
    executable(@bin, 'kube', <<~'RUBY')
      args = ARGV
      if args.include?('get') && args.include?('deployment') && args.include?('app')
        if args.include?('--ignore-not-found')
          puts ENV.fetch('HG_CD_APP_DEPLOYMENT', '')
        elsif args.any? { |arg| arg.include?('spec.replicas') }
          puts ENV.fetch('HG_CD_APP_REPLICAS', '1')
        end
      elsif args.include?('rollout')
        exit 0
      elsif args.include?('exec')
        exit ENV.fetch('HG_CD_APP_GUARD', '1') == '1' ? 0 : 1
      else
        puts 'amd64'
      end
    RUBY
    @env['KUBECTL_BIN'] = File.join(@bin, 'kube')
    @env['K3S_BIN'] = File.join(@bin, 'k3s')
    executable(@bin, 'k3s', <<~RUBY)
      record(ARGV)
      exit 1 if ARGV[1..2] == %w[images pull] && ENV['HG_CD_CTR_PULL_FAIL']
      if ARGV[1..2] == %w[images list]
        digest = ENV.fetch('HG_CD_LOCAL_DIGEST', '#{LOCAL_DIGEST}')
        refs = %w[localhost ghcr.io/ljkhyeong].flat_map do |registry|
          %w[app frontend].flat_map do |name|
            ref = "\#{registry}/happygallery-\#{name}:#{SHA}"
            [ref, "\#{ref}@\#{digest}", "\#{registry}/happygallery-\#{name}@\#{digest}"]
          end
        end
        if ARGV.include?('-q')
          puts refs
        else
          puts 'REF TYPE DIGEST SIZE'
          refs.each { |ref| puts "\#{ref} manifest \#{digest} 1MiB" }
        end
      end
    RUBY
  end

  def test_gitops_import_preserves_registry_digest_without_archive_conversion
    prepare_registry
    @env.merge!('HAPPYGALLERY_GITOPS_PHASE' => 'prepare', 'HG_CD_LOCAL_DIGEST' => DIGEST)
    _output, error, status = run_script('deploy-registry-images.sh', @release, SHA, DIGEST, DIGEST)
    assert status.success?, error
    assert_equal 2, calls.count { |call| call.first(3) == %w[k3s images pull] || call.first(4) == %w[k3s ctr images pull] }
    refute calls.any? { |call| call.first(2) == %w[docker save] || call.include?('import') }
    assert_includes calls, ['deploy.sh', '--imported', @release, SHA]
  end

  def test_gitops_import_stops_on_containerd_pull_failure_or_digest_mismatch
    prepare_registry
    @env['HAPPYGALLERY_GITOPS_PHASE'] = 'prepare'
    _output, error, status = run_script('deploy-registry-images.sh', @release, SHA, DIGEST, DIGEST)
    refute status.success?
    assert_includes error, 'digest가 다릅니다'
    refute calls.any? { |call| call.first == 'deploy.sh' }
    @env['HG_CD_CTR_PULL_FAIL'] = '1'
    _output, _error, status = run_script('deploy-registry-images.sh', @release, SHA, DIGEST, DIGEST)
    refute status.success?
    refute calls.any? { |call| call.first == 'deploy.sh' }
  end

  def test_registry_import_uses_local_digest_and_existing_deploy_without_rebuilding
    prepare_registry
    _out, error, status = run_script('deploy-registry-images.sh', @release, SHA, DIGEST, DIGEST)
    assert status.success?, error
    assert_includes calls, ['deploy.sh', '--imported', @release, SHA]
    assert calls.any? { |call| call.first(3) == %w[docker pull --platform] }
    refute calls.any? { |call| call.first(2) == %w[docker build] }
    assert_equal "PUBLIC_HOST=happy-gallery.com\n", File.read(@release)
  end

  def test_registry_pull_ignores_saved_ghcr_login_and_keeps_current_docker_daemon
    prepare_registry
    # 서버 계정에 만료된 GHCR 로그인과 기본이 아닌 Docker context가 남아 있다.
    FileUtils.mkdir_p(File.join(@dir, '.docker'))
    File.write(File.join(@dir, '.docker/config.json'),
               JSON.generate('currentContext' => 'server', 'auths' => { 'ghcr.io' => { 'auth' => 'ZXhwaXJlZA==' } }))
    daemon_log = File.join(@dir, 'daemons')
    @env.merge!('HG_CD_DAEMON_LOG' => daemon_log, 'DOCKER_CONFIG' => nil)
    # 상속된 DOCKER_HOST는 활성 context보다 우선한다. nil은 실행 환경에서 변수를 지운다.
    { nil => 'unix:///run/server.sock', 'tcp://inherited.test:2375' => 'tcp://inherited.test:2375' }.each do |inherited, expected|
      @env['DOCKER_HOST'] = inherited
      FileUtils.rm_f([@log, daemon_log])
      _out, error, status = run_script('deploy-registry-images.sh', @release, SHA, DIGEST, DIGEST)
      assert status.success?, error
      assert_includes calls, ['deploy.sh', '--imported', @release, SHA]
      daemons = File.readlines(daemon_log, chomp: true).map { |line| line.split(' ', 2) }
      assert_equal 2, daemons.count { |command, _| command == 'pull' }
      assert_equal [expected], daemons.map(&:last).uniq
    end
  end

  def test_registry_import_bootstraps_when_running_app_lacks_online_backup_guard
    prepare_registry
    @env['HG_CD_APP_DEPLOYMENT'] = 'deployment.apps/app'
    @env['HG_CD_APP_REPLICAS'] = '1'
    @env['HG_CD_APP_GUARD'] = '0'
    output, error, status = run_script('deploy-registry-images.sh', @release, SHA, DIGEST, DIGEST)
    assert status.success?, error
    assert_includes output, '검증된 R2 복구 묶음으로 최초 전환'
    assert_includes calls, ['deploy.sh', '--imported', @release, SHA]
  end

  def test_online_capable_app_does_not_require_an_old_backup_before_deploy
    prepare_registry
    @env['HG_CD_APP_DEPLOYMENT'] = 'deployment.apps/app'
    File.write(File.join(@scripts, 'prepare-cd-backup.sh'), "echo 'expired backup' >&2; exit 1\n")
    _output, error, status = run_script('deploy-registry-images.sh', @release, SHA, DIGEST, DIGEST)
    assert status.success?, error
    assert_includes calls, ['deploy.sh', '--imported', @release, SHA]
  end

  def test_legacy_app_still_requires_a_recent_verified_backup
    prepare_registry
    @env['HG_CD_APP_DEPLOYMENT'] = 'deployment.apps/app'
    @env['HG_CD_APP_GUARD'] = '0'
    File.write(File.join(@scripts, 'prepare-cd-backup.sh'), "echo 'expired backup' >&2; exit 1\n")
    _output, error, status = run_script('deploy-registry-images.sh', @release, SHA, DIGEST, DIGEST)
    refute status.success?
    assert_includes error, 'expired backup'
    refute calls.any? { |call| call.first == 'deploy.sh' }
  end

  def test_wrong_commit_architecture_or_failed_pull_never_imports_or_deploys
    prepare_registry
    [{ 'HG_CD_LABEL' => 'd' * 40 }, { 'HG_CD_ARCH' => 'arm64' }, { 'HG_CD_REF' => 'unexpected@sha256:wrong' }, { 'HG_CD_PULL_FAIL' => '1' }].each do |bad|
      @env.merge!(bad)
      FileUtils.rm_f(@log)
      _out, _error, status = run_script('deploy-registry-images.sh', @release, SHA, DIGEST, DIGEST)
      refute status.success?
      refute calls.any? { |call| call.first == 'deploy.sh' || call.first(4) == %w[k3s ctr images import] }
      bad.each_key { |key| @env.delete(key) }
    end
  end
end
