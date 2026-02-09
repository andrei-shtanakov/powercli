# Acer WMI Battery Module Setup

Acer laptops do not expose charge thresholds via standard sysfs. Instead, the out-of-tree `acer-wmi-battery` kernel module provides a binary `health_mode` toggle (80% limit or off).

Tested on: Acer Aspire A515-58P, Fedora 43, kernel 6.18.

## Prerequisites

```bash
sudo dnf install -y dkms kernel-devel-$(uname -r)
```

## Install the module

```bash
# Clone
git clone https://github.com/frederik-h/acer-wmi-battery /tmp/acer-wmi-battery
cd /tmp/acer-wmi-battery

# Create DKMS config (not included in the repo)
cat <<'EOF' | sudo tee dkms.conf
PACKAGE_NAME="acer-wmi-battery"
PACKAGE_VERSION="0.0"
BUILT_MODULE_NAME[0]="acer-wmi-battery"
DEST_MODULE_LOCATION[0]="/extra"
AUTOINSTALL="yes"
MAKE[0]="make KDIR=/lib/modules/${kernelver}/build"
CLEAN="make clean"
EOF

# Build and install via DKMS (auto-rebuilds on kernel updates)
sudo dkms add /tmp/acer-wmi-battery
sudo dkms build acer-wmi-battery/0.0
sudo dkms install acer-wmi-battery/0.0

# Load the module
sudo modprobe acer-wmi-battery
```

## Verify

```bash
ls /sys/bus/wmi/drivers/acer-wmi-battery/
# Expected: bind  calibration_mode  health_mode  module  temperature  uevent  unbind

cat /sys/bus/wmi/drivers/acer-wmi-battery/health_mode
# 0 = no limit, 1 = limit to 80%
```

## Enable 80% charge limit

```bash
echo 1 | sudo tee /sys/bus/wmi/drivers/acer-wmi-battery/health_mode
```

## Persist across reboots

The `health_mode` value resets to 0 on every boot. Two things are needed:

### 1. Auto-load the module

```bash
echo "acer-wmi-battery" | sudo tee /etc/modules-load.d/acer-wmi-battery.conf
```

### 2. Auto-enable health_mode at boot

```bash
sudo tee /etc/systemd/system/acer-battery-health.service <<'EOF'
[Unit]
Description=Enable Acer battery health mode
After=multi-user.target

[Service]
Type=oneshot
ExecStart=/bin/bash -c 'echo 1 > /sys/bus/wmi/drivers/acer-wmi-battery/health_mode'
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl enable acer-battery-health.service
```

## Uninstall

```bash
sudo dkms remove acer-wmi-battery/0.0 --all
sudo rm -f /etc/modules-load.d/acer-wmi-battery.conf
sudo rm -f /etc/systemd/system/acer-battery-health.service
sudo systemctl daemon-reload
```

## Upstream status

As of January 2026, the driver is being reviewed for inclusion in the mainline Linux kernel. Once merged (expected 6.19+), DKMS will no longer be needed.

Source: https://github.com/frederik-h/acer-wmi-battery
