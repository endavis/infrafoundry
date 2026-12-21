"""Unit tests for secrets rotation: construction, key generation, argument checks, delegation.

The rotation itself is covered in ``tests/unit/core/secrets`` (fake runner, and the real sops and
age binaries with throwaway keys).
"""

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

import pytest

from infrafoundry.core.exceptions import SecretError
from infrafoundry.core.secrets.rotation import SecretsRotator


@pytest.fixture
def temp_secrets_dir(tmp_path: Path) -> Path:
    """Create a temporary environment directory."""
    secrets_dir = tmp_path / "secrets"
    secrets_dir.mkdir()
    return secrets_dir


@pytest.mark.unit
class TestSecretsRotator:
    """Tests for SecretsRotator class."""

    def test_initialization(self, temp_secrets_dir: Path) -> None:
        """Test rotator initialization."""
        rotator = SecretsRotator(secrets_dir=temp_secrets_dir)

        assert rotator.secrets_dir == temp_secrets_dir
        assert rotator.backup_dir == temp_secrets_dir.parent / ".secrets_backups"
        assert rotator.current_backup is None

    def test_initialization_custom_backup_dir(self, temp_secrets_dir: Path, tmp_path: Path) -> None:
        """Test rotator with custom backup directory."""
        custom_backup = tmp_path / "custom_backups"
        rotator = SecretsRotator(secrets_dir=temp_secrets_dir, backup_dir=custom_backup)

        assert rotator.backup_dir == custom_backup

    @patch("shutil.which", return_value="/usr/bin/age-keygen")
    @patch("subprocess.run")
    def test_generate_age_key_success(
        self, mock_run: MagicMock, mock_which: MagicMock, temp_secrets_dir: Path
    ) -> None:
        """The public key is read with `age-keygen -y`, not parsed from the -o stderr text."""
        key_file = temp_secrets_dir / "age.key.new"

        def fake(argv: list[str], **kwargs: object) -> Mock:
            if argv[1] == "-o":  # age-keygen creates the file and prints on stderr
                Path(argv[2]).write_text("AGE-SECRET-KEY-FAKE\n", encoding="utf-8")
                return Mock(stderr="Public key: age1ignored", stdout="", returncode=0)
            return Mock(stdout="age1newkey456789\n", stderr="", returncode=0)

        mock_run.side_effect = fake
        rotator = SecretsRotator(secrets_dir=temp_secrets_dir)
        public_key = rotator.generate_age_key(key_file)

        assert public_key == "age1newkey456789"
        first, second = (c[0][0] for c in mock_run.call_args_list)
        assert first[1] == "-o" and second[1] == "-y"
        assert first[0].endswith("age-keygen")

    def test_generate_age_key_existing_file(self, temp_secrets_dir: Path) -> None:
        """Test that generation fails if key file already exists."""
        key_file = temp_secrets_dir / "existing.key"
        key_file.touch()

        rotator = SecretsRotator(secrets_dir=temp_secrets_dir)

        with pytest.raises(SecretError, match="already exists"):
            rotator.generate_age_key(key_file)

    @patch("shutil.which", return_value="/usr/bin/age-keygen")
    @patch("subprocess.run")
    def test_generate_age_key_command_failure(
        self, mock_run: MagicMock, mock_which: MagicMock, temp_secrets_dir: Path
    ) -> None:
        """Test handling of age-keygen command failure."""
        mock_run.side_effect = subprocess.CalledProcessError(1, "age-keygen", stderr="error")

        key_file = temp_secrets_dir / "age.key.new"
        rotator = SecretsRotator(secrets_dir=temp_secrets_dir)

        with pytest.raises(SecretError, match="Failed to generate age key"):
            rotator.generate_age_key(key_file)

    @patch("shutil.which", return_value=None)
    def test_generate_age_key_age_not_found(
        self, mock_which: MagicMock, temp_secrets_dir: Path
    ) -> None:
        """Test handling when age-keygen is not installed."""
        key_file = temp_secrets_dir / "age.key.new"
        rotator = SecretsRotator(secrets_dir=temp_secrets_dir)

        with pytest.raises(SecretError, match="age-keygen not found"):
            rotator.generate_age_key(key_file)

    def test_rotate_missing_parameters(self, temp_secrets_dir: Path) -> None:
        """Test that rotate fails without key parameters."""
        rotator = SecretsRotator(secrets_dir=temp_secrets_dir)

        with pytest.raises(SecretError, match="Must specify either"):
            rotator.rotate()

    def test_rotate_conflicting_parameters(self, temp_secrets_dir: Path, tmp_path: Path) -> None:
        """Test that rotate fails with conflicting parameters."""
        rotator = SecretsRotator(secrets_dir=temp_secrets_dir)
        key_file = tmp_path / "key.txt"
        key_file.touch()

        with pytest.raises(SecretError, match="Cannot specify both"):
            rotator.rotate(new_key_file=key_file, generate_new_key=True)

    def test_rotate_without_an_old_key_is_refused(
        self, temp_secrets_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """No envs/<env>/age.key and no SOPS_AGE_KEY_FILE: nothing can be rotated."""
        monkeypatch.delenv("SOPS_AGE_KEY_FILE", raising=False)
        key_file = tmp_path / "new.key"
        key_file.touch()

        with pytest.raises(SecretError, match="No old age key"):
            SecretsRotator(secrets_dir=temp_secrets_dir).rotate(new_key_file=key_file)


@pytest.mark.unit
class TestSecretManagerRotation:
    """Tests for SecretManager.rotate_secrets() method."""

    def test_rotate_secrets_calls_rotator(self, temp_secrets_dir: Path) -> None:
        """rotate_secrets delegates to SecretsRotator with only the environment directory."""
        from infrafoundry.core.secrets import SecretManager

        with patch.dict("os.environ", {"INFRAFOUNDRY_SKIP_SOPS_CHECK": "1"}):
            manager = SecretManager(env_name="test", secrets_dir=temp_secrets_dir)

        with patch("infrafoundry.core.secrets.secret_manager.SecretsRotator") as rotator_cls:
            rotator_cls.return_value.rotate.return_value = {"success": True}
            result = manager.rotate_secrets(
                generate_new_key=True, file_patterns=["a.yaml"], verify=False, keep_backup=False
            )

        rotator_cls.assert_called_once_with(secrets_dir=temp_secrets_dir)
        rotator_cls.return_value.rotate.assert_called_once_with(
            new_key_file=None,
            generate_new_key=True,
            file_patterns=["a.yaml"],
            verify=False,
            keep_backup=False,
        )
        assert result == {"success": True}
