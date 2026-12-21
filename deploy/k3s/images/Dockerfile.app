FROM eclipse-temurin:25-jre-alpine AS runtime
WORKDIR /app

ARG APP_JAR
RUN touch /app/media-backup-guard-v1 && chmod 0444 /app/media-backup-guard-v1
RUN touch /app/rolling-deployment-v1 && chmod 0444 /app/rolling-deployment-v1
COPY --chown=10001:10001 --chmod=0440 ${APP_JAR} /app/app.jar

ENV HOME=/tmp
EXPOSE 8080 8081

FROM runtime AS os-updates
RUN apk upgrade --no-cache
USER 10001:10001
ENTRYPOINT ["java", "-jar", "/app/app.jar"]
