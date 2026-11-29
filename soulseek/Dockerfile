FROM slskd/slskd:0.26.2

COPY patch-retry-all.sh /tmp/patch-retry-all.sh

RUN /bin/sh /tmp/patch-retry-all.sh /slskd/wwwroot/static/js/main.de71c3cc.js \
    && rm /tmp/patch-retry-all.sh
