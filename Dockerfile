FROM eclipse-temurin:25-jdk@sha256:a3004be8af9de358fb952d3535a3c3475d16d32430b9dff29f91a6fb8f9c8677 AS build
WORKDIR /app
COPY gradlew settings.gradle build.gradle ./
COPY gradle ./gradle
COPY application ./application
COPY adapter-in-web ./adapter-in-web
COPY adapter-out-persistence ./adapter-out-persistence
COPY adapter-out-external ./adapter-out-external
COPY domain ./domain
COPY bootstrap ./bootstrap
COPY test-support ./test-support
RUN chmod +x gradlew && ./gradlew :bootstrap:bootJar --no-daemon -x test

FROM eclipse-temurin:25-jre-alpine
WORKDIR /app
RUN apk upgrade --no-cache
COPY --from=build /app/bootstrap/build/libs/happygallery-app.jar app.jar
EXPOSE 8080
ENTRYPOINT ["java", "-jar", "app.jar"]
