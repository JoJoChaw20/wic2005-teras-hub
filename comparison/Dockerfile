ARG C2_IMAGE=teras-c2:clean
FROM ${C2_IMAGE}
# Keep the fabric packages exactly aligned with the recorded C2 environment.
RUN apt-get update && apt-get install -y --no-install-recommends nftables && \
    test "$(dpkg-query -W -f='${Version}' openvswitch-switch)" = '3.3.9-0ubuntu0.24.04.1' && \
    test "$(dpkg-query -W -f='${Version}' frr)" = '8.4.4-1.1ubuntu6.8' && \
    apt-get clean && rm -rf /var/lib/apt/lists/*
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /lab
