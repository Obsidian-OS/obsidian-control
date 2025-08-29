#!/usr/bin/env python3
import sys
import subprocess
import json
import os
from datetime import datetime
from pathlib import Path
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGridLayout, QSplitter, QPushButton, QLabel, QTextEdit, QLineEdit,
    QComboBox, QCheckBox, QFileDialog, QGroupBox, QFrame, QTreeWidget,
    QTreeWidgetItem, QTabWidget, QMessageBox, QHeaderView, QMenu,
    QProgressDialog, QInputDialog, QDialogButtonBox, QDialog, QToolBar
)
from PySide6.QtCore import Qt, QThread, Signal, QTimer, QProcess, QSize
from PySide6.QtGui import QIcon, QFont, QAction

class ObsidianCtlWorker(QThread):
    finished = Signal(str, str, int)
    progress = Signal(str)

    def __init__(self, command, args=None, use_polkit=True):
        super().__init__()
        self.command = command
        self.args = args or []
        self.use_polkit = use_polkit
        self._process = None
        self._stdout_buffer = []
        self._stderr_buffer = []

    def run(self):
        self._process = QProcess()
        self._process.readyReadStandardOutput.connect(self._read_stdout)
        self._process.readyReadStandardError.connect(self._read_stderr)
        self._process.finished.connect(self._process_finished)
        cmd = ['obsidianctl', self.command] + self.args
        full_cmd = ['pkexec'] + cmd if self.use_polkit else cmd
        try:
            self._process.start(full_cmd[0], full_cmd[1:])
            self._process.waitForFinished(-1)
        except Exception as e:
            self.progress.emit(f"Error starting process: {str(e)}")
            self.finished.emit("", str(e), 1)

    def _read_stdout(self):
        data = self._process.readAllStandardOutput().data().decode()
        if data:
            self._stdout_buffer.append(data)
            self.progress.emit(data)

    def _read_stderr(self):
        data = self._process.readAllStandardError().data().decode()
        if data:
            self._stderr_buffer.append(data)
            self.progress.emit(data)

    def _process_finished(self, exit_code, exit_status):
        stdout = "".join(self._stdout_buffer)
        stderr = "".join(self._stderr_buffer)
        self.finished.emit(stdout, stderr, exit_code)
        self.deleteLater()

    def terminate(self):
        if self._process and self._process.state() == QProcess.Running:
            self._process.terminate()
            self._process.waitForFinished(1000)
        super().terminate()

class BackupItem(QTreeWidgetItem):
    def __init__(self, backup_path, slot, timestamp, size, is_full_backup=False):
        super().__init__()
        self.backup_path = backup_path
        self.slot = slot
        self.timestamp = timestamp
        self.size = size
        self.is_full_backup = is_full_backup

        self.setText(0, slot.upper())
        self.setText(2, timestamp.strftime("%Y-%m-%d %H:%M:%S"))
        self.setText(3, self.format_size(size))
        self.setText(4, backup_path)
        self.setIcon(0, QIcon.fromTheme("drive-harddisk"))

    def format_size(self, size_bytes):
        if size_bytes == 0:
            return "Unknown"
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size_bytes < 1024.0:
                return f"{size_bytes:.1f} {unit}"
            size_bytes /= 1024.0
        return f"{size_bytes:.1f} TB"

class BackupExplorer(QWidget):
    def __init__(self):
        super().__init__()
        self.setup_ui()
        self.refresh_backups()
        self.current_worker = None

    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        
        self.backup_tree = QTreeWidget()
        self.backup_tree.setHeaderLabels(["Slot", "Type", "Date Created", "Size", "Path"])
        self.backup_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.backup_tree.customContextMenuRequested.connect(self.show_context_menu)
        self.backup_tree.setSortingEnabled(True)
        self.backup_tree.sortByColumn(2, Qt.SortOrder.DescendingOrder)

        header = self.backup_tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)

        layout.addWidget(self.backup_tree)

    def _start_worker(self, command, args=None, use_polkit=True, progress_dialog=None):
        if self.current_worker and self.current_worker.isRunning():
            self.current_worker.terminate()

        self.current_worker = ObsidianCtlWorker(command, args, use_polkit)
        if progress_dialog:
            self.current_worker.finished.connect(lambda stdout, stderr, code: (progress_dialog.close(), self._worker_finished_backup(stdout, stderr, code)))
        else:
            self.current_worker.finished.connect(self._worker_finished_backup)
        self.current_worker.start()

    def _worker_finished_backup(self, stdout, stderr, returncode):
        if returncode == 0:
            QMessageBox.information(self, "Success", "Operation completed successfully!")
            self.refresh_backups()
        else:
            cleaned_stderr = stderr.replace("Stderr:", "").strip()
            QMessageBox.critical(self, "Error", f"""Operation failed:
{cleaned_stderr}""")
        self.current_worker = None

    def refresh_backups(self):
        self.backup_tree.clear()
        backup_dirs = [Path("/var/backups/obsidianctl/slot_a"), Path("/var/backups/obsidianctl/slot_b")]

        for backup_dir in backup_dirs:
            if backup_dir.exists():
                slot = backup_dir.name.split('_')[1]
                for backup_file in backup_dir.glob("*.sfs"):
                    try:
                        is_full_backup = False
                        metadata_file = backup_file.with_suffix('.json')
                        if metadata_file.exists():
                            with open(metadata_file, 'r') as f:
                                metadata = json.load(f)
                                is_full_backup = metadata.get('is_full_backup', False)
                        stat = backup_file.stat()
                        item = BackupItem(str(backup_file), slot, datetime.fromtimestamp(stat.st_mtime), stat.st_size, is_full_backup)
                        self.backup_tree.addTopLevelItem(item)

                        if is_full_backup:
                            label = QLabel('<span style="background-color: #4CAF50; color: white; padding: 2px 5px; border-radius: 3px;">Full</span>')
                            label.setTextFormat(Qt.RichText)
                            self.backup_tree.setItemWidget(item, 1, label)
                    except Exception:
                        continue

    def show_context_menu(self, position):
        item = self.backup_tree.itemAt(position)
        if not item:
            return

        menu = QMenu(self)
        restore_action = menu.addAction(QIcon.fromTheme("document-revert"), "Restore to Slot...")
        restore_action.triggered.connect(lambda: self.restore_backup(item))
        menu.addSeparator()
        delete_action = menu.addAction(QIcon.fromTheme("edit-delete"), "Delete Backup")
        delete_action.triggered.connect(lambda: self.delete_backup(item))
        menu.addSeparator()
        info_action = menu.addAction(QIcon.fromTheme("document-properties"), "Properties")
        info_action.triggered.connect(lambda: self.show_backup_info(item))
        
        menu.exec(self.backup_tree.mapToGlobal(position))

    def restore_backup(self, item):
        slot, ok = QInputDialog.getItem(self, "Select Target Slot", "Restore backup to slot:", ['a', 'b'], 0, False)
        if ok and slot:
            reply = QMessageBox.question(self, "Confirm Restore",
                f"""Are you sure you want to restore backup to slot {slot.upper()}?
This will overwrite the current slot content.""",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if reply == QMessageBox.StandardButton.Yes:
                self._start_worker('rollback-slot', [slot, item.backup_path])

    def delete_backup(self, item):
        reply = QMessageBox.question(self, "Confirm Delete",
            f"""Are you sure you want to delete this backup?
{item.backup_path}""",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            try:
                subprocess.run(["pkexec", "rm", "-f", item.backup_path])
                self.backup_tree.takeTopLevelItem(self.backup_tree.indexOfTopLevelItem(item))
                QMessageBox.information(self, "Success", "Backup deleted successfully!")
            except Exception as e:
                QMessageBox.critical(self, "Error", f"""Failed to delete backup:
{str(e)}""")

    def show_backup_info(self, item):
        full_backup_badge = ''
        if item.is_full_backup:
            full_backup_badge = '<span style="background-color: #4CAF50; color: white; padding: 2px 5px; border-radius: 3px;">Full</span>'

        info = f"""<b>Backup Information:</b><br><br>
                   <b>Slot:</b> {item.slot.upper()}<br>
                   <b>Created:</b> {item.timestamp.strftime('%Y-%m-%d %H:%M:%S')}<br>
                   <b>Size:</b> {item.text(3)}<br>
                   <b>Path:</b> {item.backup_path}<br>
                   <b>Full System Backup:</b> {full_backup_badge if item.is_full_backup else 'No'}"""
        QMessageBox.information(self, "Backup Properties", info)

    def create_backup_dialog(self):
        dialog = CreateBackupDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            slot, custom_dir, full_system_backup = dialog.get_values()
            args = [slot]
            if custom_dir:
                args.extend(['--backup-dir', custom_dir])
            if full_system_backup:
                args.append('--full-backup')
            
            progress = QProgressDialog("Creating backup...", "Cancel", 0, 0, self)
            progress.setWindowModality(Qt.WindowModality.WindowModal)
            progress.show()
            self._start_worker('backup-slot', args, progress_dialog=progress)

    def cleanup_backups(self):
        days, ok = QInputDialog.getInt(self, "Cleanup Backups", "Delete backups older than (days):", value=30)
        if ok:
            reply = QMessageBox.question(self, "Confirm Cleanup",
                f"""This will delete all backups older than {days} days.
Continue?""",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if reply == QMessageBox.StandardButton.Yes:
                self.perform_cleanup(days)

    def perform_cleanup(self, days):
        cutoff_time = datetime.now().timestamp() - (days * 24 * 60 * 60)
        deleted_count = 0
        for i in range(self.backup_tree.topLevelItemCount() - 1, -1, -1):
            item = self.backup_tree.topLevelItem(i)
            if item.timestamp.timestamp() < cutoff_time:
                try:
                    subprocess.run(["pkexec", "rm", "-f", item.backup_path], capture_output=True, text=True)
                    self.backup_tree.takeTopLevelItem(i)
                    deleted_count += 1
                except Exception:
                    continue
        QMessageBox.information(self, "Cleanup Complete", f"Deleted {deleted_count} old backups.")

class CreateBackupDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Create New Backup")
        self.setModal(True)
        self.setup_ui()

    def setup_ui(self):
        layout = QVBoxLayout(self)
        form_layout = QGridLayout()
        form_layout.addWidget(QLabel("Slot to backup:"), 0, 0)
        self.slot_combo = QComboBox()
        self.slot_combo.addItems(['a', 'b'])
        form_layout.addWidget(self.slot_combo, 0, 1)
        form_layout.addWidget(QLabel("Custom directory (optional):"), 1, 0)
        dir_layout = QHBoxLayout()
        self.dir_edit = QLineEdit()
        dir_layout.addWidget(self.dir_edit)
        browse_btn = QPushButton(QIcon.fromTheme("document-open-folder"), "")
        browse_btn.clicked.connect(self.browse_directory)
        dir_layout.addWidget(browse_btn)
        form_layout.addLayout(dir_layout, 1, 1)
        self.full_system_backup_checkbox = QCheckBox("Full system backup (includes shared partitions)")
        form_layout.addWidget(self.full_system_backup_checkbox, 2, 0, 1, 2)
        layout.addLayout(form_layout)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def browse_directory(self):
        if dir_path := QFileDialog.getExistingDirectory(self, "Select Backup Directory"):
            self.dir_edit.setText(dir_path)

    def get_values(self):
        return self.slot_combo.currentText(), self.dir_edit.text() or None, self.full_system_backup_checkbox.isChecked()

class SlotOperationsWidget(QWidget):
    def __init__(self):
        super().__init__()
        self.setup_ui()
        self.current_worker = None

    def setup_ui(self):
        layout = QVBoxLayout(self)
        switch_group = QGroupBox("Slot Switching")
        switch_layout = QGridLayout(switch_group)
        switch_layout.addWidget(QLabel("Target slot:"), 0, 0)
        self.switch_slot_combo = QComboBox()
        self.switch_slot_combo.addItems(['a', 'b'])
        switch_layout.addWidget(self.switch_slot_combo, 0, 1)
        switch_btn = QPushButton(QIcon.fromTheme("system-switch-user"), "Switch Active Slot")
        switch_btn.clicked.connect(self.switch_slot)
        switch_layout.addWidget(switch_btn, 1, 0)
        switch_once_btn = QPushButton(QIcon.fromTheme("go-next"), "Switch Once (Next Boot)")
        switch_once_btn.clicked.connect(self.switch_once)
        switch_layout.addWidget(switch_once_btn, 1, 1)
        layout.addWidget(switch_group)

        sync_group = QGroupBox("Slot Synchronization")
        sync_layout = QGridLayout(sync_group)
        sync_layout.addWidget(QLabel("Sync to inactive slot:"), 0, 0)
        self.sync_slot_combo = QComboBox()
        self.sync_slot_combo.addItems(['a', 'b'])
        sync_layout.addWidget(self.sync_slot_combo, 0, 1)
        sync_btn = QPushButton(QIcon.fromTheme("folder-sync"), "Sync Slots")
        sync_btn.clicked.connect(self.sync_slots)
        sync_layout.addWidget(sync_btn, 1, 0, 1, 2)
        layout.addWidget(sync_group)

        diff_group = QGroupBox("Slot Analysis")
        diff_layout = QHBoxLayout(diff_group)
        diff_btn = QPushButton(QIcon.fromTheme("edit-diff"), "Show Slot Differences")
        diff_btn.clicked.connect(self.show_slot_diff)
        diff_layout.addWidget(diff_btn)
        health_btn = QPushButton(QIcon.fromTheme("health-check"), "Check Slot Health")
        health_btn.clicked.connect(self.check_health)
        diff_layout.addWidget(health_btn)
        layout.addWidget(diff_group)

        self.output_area = QTextEdit()
        self.output_area.setReadOnly(True)
        self.output_area.setFont(QFont("monospace"))
        layout.addWidget(self.output_area)
        layout.addStretch()

    def _start_worker(self, command, args=None, use_polkit=True):
        if self.current_worker and self.current_worker.isRunning():
            self.current_worker.terminate()
        self.output_area.clear()
        self.current_worker = ObsidianCtlWorker(command, args, use_polkit)
        self.current_worker.progress.connect(self.output_area.append)
        self.current_worker.finished.connect(self._worker_finished)
        self.current_worker.start()

    def _worker_finished(self, stdout, stderr, returncode):
        if returncode != 0:
            msg = stderr.replace("Stderr:", "").strip() or f"Command failed with exit code {returncode}"
            self.output_area.append(f"""<br><b>Error:</b> {msg}""")
        else:
            self.output_area.append("""<br><b>Command completed successfully.</b>""")
        self.current_worker = None

    def switch_slot(self):
        slot = self.switch_slot_combo.currentText()
        if QMessageBox.question(self, "Confirm Switch", f"""Switch to slot {slot.upper()}? This will take effect on next reboot.""",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self._start_worker('switch', [slot])

    def switch_once(self):
        slot = self.switch_slot_combo.currentText()
        if QMessageBox.question(self, "Confirm Switch Once", f"""Switch to slot {slot.upper()} for next boot only?""",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self._start_worker('switch-once', [slot])

    def sync_slots(self):
        slot = self.sync_slot_combo.currentText()
        if QMessageBox.question(self, "Confirm Sync", f"""Sync current slot to slot {slot.upper()}? This will overwrite slot {slot.upper()}.""",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self._start_worker('sync', [slot])

    def show_slot_diff(self):
        self._start_worker('slot-diff')

    def check_health(self):
        self._start_worker('health-check')

class UpdateWidget(QWidget):
    def __init__(self):
        super().__init__()
        self.setup_ui()
        self.current_worker = None
        self.break_system_action = QAction("Break system", self)
        self.break_system_action.setCheckable(True)
        self.context_menu_unlocked = False

    def setup_ui(self):
        layout = QVBoxLayout(self)
        local_group = QGroupBox("Local System Update")
        local_layout = QGridLayout(local_group)
        local_layout.addWidget(QLabel("Target slot:"), 0, 0)
        self.update_slot_combo = QComboBox()
        self.update_slot_combo.addItems(['a', 'b'])
        local_layout.addWidget(self.update_slot_combo, 0, 1)
        local_layout.addWidget(QLabel("System image:"), 1, 0)
        
        dir_layout = QHBoxLayout()
        self.image_path_edit = QLineEdit()
        dir_layout.addWidget(self.image_path_edit)
        browse_btn = QPushButton(QIcon.fromTheme("document-open"), "")
        browse_btn.clicked.connect(self.browse_image)
        dir_layout.addWidget(browse_btn)
        local_layout.addLayout(dir_layout, 1, 1)

        update_btn = QPushButton(QIcon.fromTheme("system-software-update"), "Update Slot from File")
        update_btn.clicked.connect(self.update_slot)
        local_layout.addWidget(update_btn, 2, 0, 1, 2)
        layout.addWidget(local_group)

        net_group = QGroupBox("Network Update")
        net_layout = QGridLayout(net_group)
        net_layout.addWidget(QLabel("Target slot:"), 0, 0)
        self.netupdate_slot_combo = QComboBox()
        self.netupdate_slot_combo.addItems(['a', 'b'])
        net_layout.addWidget(self.netupdate_slot_combo, 0, 1)
        netupdate_btn = QPushButton(QIcon.fromTheme("download"), "Download & Update")
        netupdate_btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        netupdate_btn.customContextMenuRequested.connect(self.show_netupdate_context_menu)
        netupdate_btn.clicked.connect(self.netupdate_slot)
        net_layout.addWidget(netupdate_btn, 1, 0, 1, 2)
        layout.addWidget(net_group)

        self.output_area = QTextEdit()
        self.output_area.setReadOnly(True)
        self.output_area.setFont(QFont("monospace"))
        layout.addWidget(self.output_area)
        layout.addStretch()

    def unlock_context_menu(self):
        self.context_menu_unlocked = True

    def _start_worker(self, command, args=None, use_polkit=True):
        if self.current_worker and self.current_worker.isRunning():
            self.current_worker.terminate()
        self.output_area.clear()
        self.current_worker = ObsidianCtlWorker(command, args, use_polkit)
        self.current_worker.progress.connect(self.output_area.append)
        self.current_worker.finished.connect(self._worker_finished)
        self.current_worker.start()

    def _worker_finished(self, stdout, stderr, returncode):
        if returncode != 0:
            msg = stderr.replace("Stderr:", "").strip() or f"Command failed with exit code {returncode}"
            self.output_area.append(f"""<br><b>Error:</b> {msg}""")
            QMessageBox.critical(self, "Error", f"""Update failed:
{msg}""")
        else:
            self.output_area.append("""<br><b>Update completed successfully.</b>""")
            QMessageBox.information(self, "Success", "Update completed successfully!")
        self.current_worker = None

    def browse_image(self):
        if file_path := QFileDialog.getOpenFileName(self, "Select System Image", "", "SquashFS Files (*.sfs);;All Files (*)")[0]:
            self.image_path_edit.setText(file_path)

    def update_slot(self):
        slot = self.update_slot_combo.currentText()
        image_path = self.image_path_edit.text()
        if not image_path or not Path(image_path).exists():
            QMessageBox.warning(self, "Warning", "Please select a valid system image file.")
            return
        if QMessageBox.question(self, "Confirm Update", f"""Update slot {slot.upper()} with selected image?
This will overwrite the slot.""",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self._start_worker('update', [slot, image_path])

    def netupdate_slot(self):
        slot = self.netupdate_slot_combo.currentText()
        if QMessageBox.question(self, "Confirm Network Update", f"""Download and update slot {slot.upper()} from network?""",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            progress = QProgressDialog("Downloading and applying update...", "Cancel", 0, 0, self)
            progress.setWindowModality(Qt.WindowModality.WindowModal)
            progress.show()
            
            args = [slot]
            if self.break_system_action.isChecked():
                args.append('--break-system')

            self.current_worker = ObsidianCtlWorker('netupdate', args)
            self.current_worker.progress.connect(self.output_area.append)
            self.current_worker.finished.connect(lambda stdout, stderr, code: (progress.close(), self._worker_finished(stdout, stderr, code)))
            self.current_worker.start()

    def show_netupdate_context_menu(self, pos):
        if not self.context_menu_unlocked:
            return
        context_menu = QMenu(self)
        context_menu.addAction(self.break_system_action)
        
        netupdate_btn = self.sender()
        if netupdate_btn:
            context_menu.exec(netupdate_btn.mapToGlobal(pos))

class SlotEnvironmentWidget(QWidget):
    def __init__(self):
        super().__init__()
        self.setup_ui()
        self.current_worker = None

    def setup_ui(self):
        layout = QVBoxLayout(self)
        chroot_group = QGroupBox("Enter Slot Environment")
        chroot_layout = QGridLayout(chroot_group)
        chroot_layout.addWidget(QLabel("Target slot:"), 0, 0)
        self.chroot_slot_combo = QComboBox()
        self.chroot_slot_combo.addItems(['a', 'b'])
        chroot_layout.addWidget(self.chroot_slot_combo, 0, 1)
        self.enable_networking = QCheckBox("Enable networking")
        chroot_layout.addWidget(self.enable_networking, 1, 0, 1, 2)
        self.mount_essentials = QCheckBox("Mount essentials (/proc, /sys, /dev)")
        self.mount_essentials.setChecked(True)
        chroot_layout.addWidget(self.mount_essentials, 2, 0, 1, 2)
        self.mount_home = QCheckBox("Mount /home")
        chroot_layout.addWidget(self.mount_home, 3, 0, 1, 2)
        self.mount_root = QCheckBox("Mount /root")
        chroot_layout.addWidget(self.mount_root, 4, 0, 1, 2)
        enter_btn = QPushButton(QIcon.fromTheme("utilities-terminal"), "Open Terminal in Slot")
        enter_btn.clicked.connect(self.enter_slot)
        chroot_layout.addWidget(enter_btn, 5, 0, 1, 2)
        layout.addWidget(chroot_group)

        verify_group = QGroupBox("Integrity Verification")
        verify_layout = QGridLayout(verify_group)
        verify_layout.addWidget(QLabel("Verify slot:"), 0, 0)
        self.verify_slot_combo = QComboBox()
        self.verify_slot_combo.addItems(['a', 'b'])
        verify_layout.addWidget(self.verify_slot_combo, 0, 1)
        verify_btn = QPushButton(QIcon.fromTheme("document-encrypted"), "Verify Integrity")
        verify_btn.clicked.connect(self.verify_integrity)
        verify_layout.addWidget(verify_btn, 1, 0, 1, 2)
        layout.addWidget(verify_group)

        self.output_area = QTextEdit()
        self.output_area.setReadOnly(True)
        self.output_area.setFont(QFont("monospace"))
        layout.addWidget(self.output_area)
        layout.addStretch()

    def _start_worker(self, command, args=None, use_polkit=True):
        if self.current_worker and self.current_worker.isRunning():
            self.current_worker.terminate()
        self.output_area.clear()
        self.current_worker = ObsidianCtlWorker(command, args, use_polkit)
        self.current_worker.progress.connect(self.output_area.append)
        self.current_worker.finished.connect(self._worker_finished)
        self.current_worker.start()

    def _worker_finished(self, stdout, stderr, returncode):
        if returncode != 0:
            msg = stderr.replace("Stderr:", "").strip() or f"Command failed with exit code {returncode}"
            self.output_area.append(f"""<br><b>Error:</b> {msg}""")
        else:
            self.output_area.append("""<br><b>Command completed successfully.</b>""")
        self.current_worker = None

    def enter_slot(self):
        slot = self.chroot_slot_combo.currentText()
        args = ['obsidianctl', 'enter-slot', slot]
        if self.enable_networking.isChecked(): args.append('--enable-networking')
        if self.mount_essentials.isChecked(): args.append('--mount-essentials')
        if self.mount_home.isChecked(): args.append('--mount-home')
        if self.mount_root.isChecked(): args.append('--mount-root')
        try:
            subprocess.Popen(['konsole', '-e', 'pkexec'] + args)
            self.output_area.setPlainText(f"Opening terminal for slot {slot.upper()}...")
        except Exception as e:
            self.output_area.setPlainText(str(e).replace("Stderr:", "").strip())

    def verify_integrity(self):
        self._start_worker('verify-integrity', [self.verify_slot_combo.currentText()])

class ObsidianOSControlCenter(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ObsidianOS Control Center")
        self.setWindowIcon(QIcon.fromTheme("preferences-system"))
        self.setMinimumSize(900, 700)
        self.setup_ui()

    def setup_ui(self):
        self.setup_actions()
        self.setup_menu()
        self.setup_toolbar()
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        layout = QVBoxLayout(central_widget)
        tabs = QTabWidget()
        self.backup_explorer = BackupExplorer()
        self.slot_ops = SlotOperationsWidget()
        self.update_widget = UpdateWidget()
        self.env_widget = SlotEnvironmentWidget()
        tabs.addTab(self.backup_explorer, QIcon.fromTheme("folder-saved-search"), "Backups")
        tabs.addTab(self.slot_ops, QIcon.fromTheme("system-run"), "Slots")
        tabs.addTab(self.update_widget, QIcon.fromTheme("system-software-update"), "System Updates")
        tabs.addTab(self.env_widget, QIcon.fromTheme("utilities-terminal"), "Slot Environment")
        layout.addWidget(tabs)

    def setup_actions(self):
        self.quit_action = QAction(QIcon.fromTheme("application-exit"), "&Quit", self)
        self.quit_action.triggered.connect(self.close)
        self.create_backup_action = QAction(QIcon.fromTheme("document-new"), "Create &Backup...", self)
        self.create_backup_action.triggered.connect(lambda: self.backup_explorer.create_backup_dialog())
        self.refresh_action = QAction(QIcon.fromTheme("view-refresh"), "&Refresh Backups", self)
        self.refresh_action.triggered.connect(lambda: self.backup_explorer.refresh_backups())
        self.cleanup_action = QAction(QIcon.fromTheme("edit-clear-all"), "&Cleanup Old Backups...", self)
        self.cleanup_action.triggered.connect(lambda: self.backup_explorer.cleanup_backups())
        self.about_action = QAction(QIcon.fromTheme("help-about"), "&About", self)
        self.about_action.triggered.connect(self.show_about_dialog)

    def setup_menu(self):
        menu_bar = self.menuBar()
        file_menu = menu_bar.addMenu("&File")
        file_menu.addAction(self.create_backup_action)
        file_menu.addSeparator()
        file_menu.addAction(self.quit_action)
        edit_menu = menu_bar.addMenu("&Edit")
        edit_menu.addAction(self.refresh_action)
        edit_menu.addAction(self.cleanup_action)
        help_menu = menu_bar.addMenu("&Help")
        help_menu.addAction(self.about_action)

    def setup_toolbar(self):
        toolbar = QToolBar("Main Toolbar")
        toolbar.setIconSize(QSize(22, 22))
        self.addToolBar(toolbar)
        toolbar.addAction(self.create_backup_action)
        toolbar.addAction(self.refresh_action)
        toolbar.addAction(self.cleanup_action)
    def show_about_dialog(self):
        version = QApplication.applicationVersion()
        about_text = f"""        <h2>ObsidianOS Control Center</h2>
        <p>Version {version}</p>
        <p>A graphical control panel for managing ObsidianOS backups, slots, and updates.</p>
        <p>An official ObsidianOS Application.</p>
    """
        msg_box = QMessageBox(self)
        msg_box.setWindowTitle("About ObsidianOS Control Center")
        msg_box.setTextFormat(Qt.RichText)
        msg_box.setText(about_text)
        msg_box.setIconPixmap(QIcon.fromTheme("preferences-system").pixmap(64, 64))
        
        source_code_button = msg_box.addButton("Source Code", QMessageBox.ActionRole)
        msg_box.addButton(QMessageBox.Ok)

        msg_box.exec()

        if msg_box.clickedButton() == source_code_button:
            subprocess.Popen(['xdg-open', "https://github.com/Obsidian-OS/obsidian-control"])
            self.update_widget.unlock_context_menu()

def main():
    app = QApplication(sys.argv)
    app.setApplicationName("ObsidianOS Control Center")
    app.setApplicationVersion("1.0.0")
    app.setOrganizationName("ObsidianOS")
    try:
        if subprocess.run(['obsidianctl', '--help'], capture_output=True).returncode != 0:
            raise FileNotFoundError()
    except FileNotFoundError:
        QMessageBox.critical(None, "Error", """The 'obsidianctl' command was not found.
Please ensure ObsidianOS system tools are correctly installed and in your PATH.""")
        sys.exit(1)

    window = ObsidianOSControlCenter()
    window.show()
    sys.exit(app.exec())

if __name__ == '__main__':
    main()
