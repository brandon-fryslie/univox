# ==========================================
# Stage 1: Builder
# ==========================================
FROM debian:bullseye AS builder

# 1. Install heavy build dependencies
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -yq \
    build-essential cmake automake autoconf libtool pkg-config \
    libssl-dev zlib1g-dev libsqlite3-dev libcurl4-openssl-dev \
    libpcre3-dev libspeex-dev libspeexdsp-dev libldns-dev \
    libedit-dev libtiff5-dev yasm libopus-dev libsndfile1-dev \
    uuid-dev libpq-dev liblua5.2-dev git wget

WORKDIR /usr/src

# 2. Clone FreeSWITCH 1.10 Stable
RUN git clone -b v1.10 https://github.com/signalwire/freeswitch.git

# 3. Build sofia-sip (Required for SIP)
RUN git clone https://github.com/freeswitch/sofia-sip.git && \
    cd sofia-sip && ./bootstrap.sh && ./configure && make -j$(nproc) && make install

# 4. Build spandsp (Required for C++ headers during FreeSWITCH configure)
RUN git clone https://github.com/freeswitch/spandsp.git && \
    cd spandsp && ./bootstrap.sh && ./configure && make -j$(nproc) && make install

# 5. Register libraries so FreeSWITCH ./configure can find them
ENV PKG_CONFIG_PATH=/usr/local/lib/pkgconfig:${PKG_CONFIG_PATH}
RUN ldconfig

WORKDIR /usr/src/freeswitch

# 6. Bootstrap and surgically disable unnecessary/breaking modules
RUN ./bootstrap.sh -j && \
    sed -i 's|#applications/mod_curl|applications/mod_curl|g' modules.conf && \
    sed -i 's|endpoints/mod_verto|#endpoints/mod_verto|g' modules.conf && \
    sed -i 's|endpoints/mod_rtc|#endpoints/mod_rtc|g' modules.conf && \
    sed -i 's|applications/mod_signalwire|#applications/mod_signalwire|g' modules.conf && \
    sed -i 's|applications/mod_cv|#applications/mod_cv|g' modules.conf && \
    sed -i 's|applications/mod_av|#applications/mod_av|g' modules.conf && \
    sed -i 's|formats/mod_vlc|#formats/mod_vlc|g' modules.conf && \
    sed -i 's|applications/mod_spandsp|#applications/mod_spandsp|g' modules.conf

# 7. Patch source templates, configure, compile, and install
# Patching conf/vanilla ensures make samples copies the correct configuration
RUN sed -i 's|name="listen-ip" value="::"|name="listen-ip" value="0.0.0.0"|g' conf/vanilla/autoload_configs/event_socket.conf.xml && \
    sed -i 's|name="apply-inbound-acl" value="loopback.auto"|name="apply-inbound-acl" value="any_v4.auto"|g' conf/vanilla/autoload_configs/event_socket.conf.xml && \
    sed -i 's|<load module="mod_rtc"/>||g' conf/vanilla/autoload_configs/modules.conf.xml && \
    sed -i 's|<load module="mod_verto"/>||g' conf/vanilla/autoload_configs/modules.conf.xml && \
    sed -i 's|<load module="mod_signalwire"/>||g' conf/vanilla/autoload_configs/modules.conf.xml && \
    sed -i 's|<load module="mod_av"/>||g' conf/vanilla/autoload_configs/modules.conf.xml && \
    sed -i 's|<load module="mod_spandsp"/>||g' conf/vanilla/autoload_configs/modules.conf.xml && \
    ./configure --prefix=/usr/local/freeswitch && \
    make -j$(nproc) && \
    make install && \
    make samples
# ==========================================
# Stage 2: Runtime
# ==========================================
FROM debian:bullseye-slim

# 1. Install lightweight runtime dependencies & debugging tools 
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -yq \
    libssl1.1 zlib1g libsqlite3-0 libcurl4 libpcre3 \
    libspeex1 libspeexdsp1 libldns3 libedit2 libtiff5 \
    libopus0 libsndfile1 uuid libpq5 liblua5.2-0 \
    curl vim ngrep net-tools iputils-ping \
    && rm -rf /var/lib/apt/lists/*

# 2. Copy FreeSWITCH binaries and configurations from builder
COPY --from=builder /usr/local/freeswitch /usr/local/freeswitch
COPY --from=builder /usr/local/lib/libsofia* /usr/local/lib/
COPY --from=builder /usr/local/lib/libspandsp* /usr/local/lib/

# ⚡ PERMANENT SURGICAL UPDATE (Stage 2)
RUN \
    # 1. EXPLICITLY OVERWRITE Event Socket to guarantee open ACL (no comments)
    cat <<'EOF' > /usr/local/freeswitch/etc/freeswitch/autoload_configs/event_socket.conf.xml
<configuration name="event_socket.conf" description="Socket Client">
  <settings>
    <param name="nat-map" value="false"/>
    <param name="listen-ip" value="0.0.0.0"/>
    <param name="listen-port" value="8021"/>
    <param name="password" value="ClueCon"/>
    <param name="apply-inbound-acl" value="any_v4.auto"/>
  </settings>
</configuration>
EOF

RUN \
    # 2. AGGRESSIVELY STRIP STUN auto-discovery from global variables
    sed -i '/stun-set/d' /usr/local/freeswitch/etc/freeswitch/vars.xml && \
    # 3. Purge all auto-generated SIP profiles to destroy NAT side-effects
    rm -rf /usr/local/freeswitch/etc/freeswitch/sip_profiles/* && \
    mkdir -p /usr/local/freeswitch/etc/freeswitch/sip_profiles && \
    # 4. Inject a pristine, NAT-disabled profile using dynamic Docker IPs
    cat <<'EOF' > /usr/local/freeswitch/etc/freeswitch/sip_profiles/drachtio_mrf.xml
<profile name="drachtio_mrf">
  <settings>
    <param name="sip-ip" value="$${local_ip_v4}"/>
    <param name="rtp-ip" value="$${local_ip_v4}"/>
    <param name="ext-sip-ip" value="$${local_ip_v4}"/>
    <param name="ext-rtp-ip" value="$${local_ip_v4}"/>
    <param name="listen-port" value="5060"/>
    <param name="context" value="public"/>
    <param name="auth-calls" value="false"/>
    <param name="inbound-codec-prefs" value="PCMU,PCMA,OPUS,G722"/>
    <param name="outbound-codec-prefs" value="PCMU,PCMA,OPUS,G722"/>
  </settings>
</profile>
EOF

# 4. Map the libraries into the OS dynamic linker cache
RUN echo "/usr/local/freeswitch/lib" > /etc/ld.so.conf.d/freeswitch.conf && \
    echo "/usr/local/lib" > /etc/ld.so.conf.d/local.conf && \
    ldconfig

# 5. Create symlinks for easy CLI access
RUN ln -s /usr/local/freeswitch/bin/freeswitch /usr/bin/freeswitch && \
    ln -s /usr/local/freeswitch/bin/fs_cli /usr/bin/fs_cli

WORKDIR /usr/local/freeswitch

# 6. Execution explicitly deferred to docker-compose.yml