# Trace frontend changes from the asset build to the files served by the final image.
# Build the static bundle, then serve it from nginx. Two stages so the runtime image
# carries no node_modules — it is ~50MB instead of ~500MB.
FROM node:22-alpine AS build
WORKDIR /app
COPY web/package*.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM nginx:alpine
COPY web/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
