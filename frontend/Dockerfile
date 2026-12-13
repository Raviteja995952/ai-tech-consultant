FROM node:22-slim AS build
WORKDIR /app
COPY package*.json ./
RUN npm ci
COPY . .
ARG VITE_TASK1_URL
ARG VITE_TASK2_URL
ARG VITE_TASK3_URL
ENV VITE_TASK1_URL=$VITE_TASK1_URL VITE_TASK2_URL=$VITE_TASK2_URL VITE_TASK3_URL=$VITE_TASK3_URL
RUN npx vite build
FROM nginx:alpine
COPY --from=build /app/dist /usr/share/nginx/html
