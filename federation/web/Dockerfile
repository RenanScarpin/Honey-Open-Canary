FROM nginx:1.27-alpine@sha256:65645c7bb6a0661892a8b03b89d0743208a18dd2f3f17a54ef4b76fb8e2f2a10
COPY federation/web/nginx.conf /etc/nginx/nginx.conf
COPY federation/web/index.html federation/web/style.css federation/web/app.js federation/web/results.js /usr/share/nginx/html/
# Run the foreground process directly; writable cache/runtime paths are tmpfs.
ENTRYPOINT ["nginx", "-g", "daemon off;"]
