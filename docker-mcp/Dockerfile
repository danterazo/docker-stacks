FROM docker.io/library/alpine:3.23 AS source

ARG DISCORD_MCP_REF=e134c03714cfadf786b686e3045b92537042a240
RUN apk add --no-cache git \
    && git clone https://github.com/SaseQ/discord-mcp.git /src \
    && git -C /src checkout "$DISCORD_MCP_REF"

FROM docker.io/library/maven:3.9.6-amazoncorretto-17 AS build

COPY --from=source /src /src
WORKDIR /src
RUN mvn clean package -DskipTests

FROM docker.io/library/amazoncorretto:17-alpine

WORKDIR /app
COPY --from=build /src/target/*.jar app.jar
RUN addgroup -S app \
    && adduser -S -G app app \
    && mkdir -p /app/target/logs \
    && chown -R app:app /app/target

USER app
EXPOSE 8085
ENTRYPOINT ["java", "-jar", "app.jar"]
