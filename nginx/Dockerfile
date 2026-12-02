FROM nginx:1.27-alpine
COPY frontend/dist /usr/share/nginx/html
COPY nginx/nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 80 8080 8081
CMD ["nginx", "-g", "daemon off;"]
