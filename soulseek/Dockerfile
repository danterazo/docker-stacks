FROM slskd/slskd:canary

COPY patch-retry-all.sh /tmp/patch-retry-all.sh

RUN /bin/sh /tmp/patch-retry-all.sh /slskd/wwwroot/static/js \
    && rm /tmp/patch-retry-all.sh
