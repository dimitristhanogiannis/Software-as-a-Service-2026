FROM node:18-alpine AS build
WORKDIR /app
COPY package*.json ./
RUN npm ci
COPY . .

# Public backend URL passed by Docker Compose during the frontend build.
ARG VITE_ORCHESTRATOR_URL=http://localhost:8080

# Make it available to Vite. The URL is embedded in the generated JavaScript,
# so changing it requires rebuilding the frontend image.
ENV VITE_ORCHESTRATOR_URL=${VITE_ORCHESTRATOR_URL}

RUN npm run build

FROM nginx:alpine
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
