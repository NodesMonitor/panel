client_max_body_size 32k;
add_header X-Content-Type-Options nosniff always;
add_header X-Frame-Options DENY always;
add_header Referrer-Policy no-referrer always;
proxy_set_header Host $http_host;
location = /ready { proxy_pass http://metrics; }
location = /api/ready { proxy_pass http://api/ready; }
location ~ ^/api/(login|password)$ {
    limit_req zone=login burst=6 nodelay;
    limit_req_status 429;
    proxy_pass http://api;
}
location /api/ { proxy_pass http://api; }
location /metrics/ { proxy_pass http://metrics; }
location /ws/ {
    proxy_set_header Host $http_host;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_http_version 1.1;
    proxy_read_timeout 75s;
    proxy_pass http://metrics;
}
location / { proxy_pass http://web; }
