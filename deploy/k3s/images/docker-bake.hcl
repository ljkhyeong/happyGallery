variable "IMAGE_PROFILE" {
  default = "production"
}

variable "GITHUB_SHA" {
  default = ""
}

variable "VITE_TOSS_CLIENT_KEY" {
  default = ""
}

variable "VITE_SENTRY_DSN" {
  default = ""
}

variable "VITE_SENTRY_TRACES_SAMPLE_RATE" {
  default = "0.1"
}

group "default" {
  targets = ["app", "frontend"]
}

target "common" {
  context = "."
  platforms = ["linux/amd64"]
  pull = true
  # OS 패치 조회는 매번 수행하고 의존성·앱 계층만 캐시한다.
  no-cache-filter = ["os-updates"]
  labels = {
    "org.opencontainers.image.revision" = GITHUB_SHA
    "org.opencontainers.image.source" = "https://github.com/ljkhyeong/happyGallery"
  }
}

target "app" {
  inherits = ["common"]
  dockerfile = "deploy/k3s/images/Dockerfile.app"
  tags = ["happygallery-app:${IMAGE_PROFILE}"]
  args = {
    APP_JAR = "bootstrap/build/libs/happygallery-app.jar"
  }
}

target "frontend" {
  inherits = ["common"]
  dockerfile = "deploy/k3s/images/Dockerfile.frontend"
  tags = ["happygallery-frontend:${IMAGE_PROFILE}"]
  args = {
    VITE_TOSS_CLIENT_KEY = VITE_TOSS_CLIENT_KEY
    VITE_SENTRY_DSN = VITE_SENTRY_DSN
    VITE_SENTRY_ENVIRONMENT = "production"
    VITE_SENTRY_RELEASE = "happygallery@${GITHUB_SHA}"
    VITE_SENTRY_TRACES_SAMPLE_RATE = VITE_SENTRY_TRACES_SAMPLE_RATE
  }
}
