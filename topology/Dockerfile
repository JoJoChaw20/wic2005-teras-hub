FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    mininet openvswitch-switch frr iproute2 iputils-ping tcpdump python3-yaml \
    python3-scapy python3-pytest procps curl ethtool && \
    (apt-get install -y --no-install-recommends libyang2-tools || apt-get install -y --no-install-recommends libyang-tools) && \
    apt-get clean && rm -rf /var/lib/apt/lists/*
WORKDIR /lab
CMD ["bash"]
