.PHONY: install install-user install-system uninstall dev

PROJECT_DIR := $(CURDIR)

# Install for current user (no root needed for monitoring)
install-user:
	uv sync --extra all
	mkdir -p ~/.config/systemd/user
	sed 's|__PROJECT_DIR__|$(PROJECT_DIR)|g' systemd/powerctld-user.service > ~/.config/systemd/user/powerctld.service
	systemctl --user daemon-reload
	systemctl --user enable --now powerctld
	mkdir -p ~/.config/autostart
	sed 's|__PROJECT_DIR__|$(PROJECT_DIR)|g' systemd/powerctl-tray.desktop > ~/.config/autostart/powerctl-tray.desktop
	@echo "✓ Installed for user. Run 'uv run powerctl status' to check."

# Install system-wide (root, enables threshold writing)
install-system:
	uv sync --extra all
	sudo mkdir -p /var/lib/powerctl /etc/powerctl
	sed 's|__PROJECT_DIR__|$(PROJECT_DIR)|g' systemd/powerctld.service | sudo tee /etc/systemd/system/powerctld.service > /dev/null
	sudo cp systemd/99-powerctl-battery.rules /etc/udev/rules.d/
	sudo groupadd -f powerctl
	sudo usermod -aG powerctl $(USER)
	sudo udevadm control --reload-rules
	sudo udevadm trigger
	sudo systemctl daemon-reload
	sudo systemctl enable --now powerctld
	mkdir -p ~/.config/autostart
	sed 's|__PROJECT_DIR__|$(PROJECT_DIR)|g' systemd/powerctl-tray.desktop > ~/.config/autostart/powerctl-tray.desktop
	@echo "✓ Installed system-wide. Log out and back in for group membership."
	@echo "  Then run 'uv run powerctl status' to check."

# Development mode
dev:
	uv sync --extra all
	@echo "✓ Dev install complete. Run: uv run python -m src.cli status"

uninstall:
	-systemctl --user disable --now powerctld 2>/dev/null
	-sudo systemctl disable --now powerctld 2>/dev/null
	-rm -f ~/.config/systemd/user/powerctld.service
	-sudo rm -f /etc/systemd/system/powerctld.service
	-sudo rm -f /etc/udev/rules.d/99-powerctl-battery.rules
	-rm -f ~/.config/autostart/powerctl-tray.desktop
	uv pip uninstall powerctl
	@echo "✓ Uninstalled."
