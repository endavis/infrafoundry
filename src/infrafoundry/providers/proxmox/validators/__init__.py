"""Specialized validators for Proxmox resources."""

from infrafoundry.providers.proxmox.validators.backup_config_validator import (
    BackupConfigValidator,
)
from infrafoundry.providers.proxmox.validators.container_config_validator import (
    ContainerConfigValidator,
)
from infrafoundry.providers.proxmox.validators.corosync_config_validator import (
    CorosyncConfigValidator,
)
from infrafoundry.providers.proxmox.validators.network_validator import NetworkValidator
from infrafoundry.providers.proxmox.validators.node_address_config_validator import (
    NodeAddressConfigValidator,
)
from infrafoundry.providers.proxmox.validators.node_validator import NodeValidator
from infrafoundry.providers.proxmox.validators.node_vlan_config_validator import (
    NodeVlanConfigValidator,
)
from infrafoundry.providers.proxmox.validators.sdn_config_validator import SDNConfigValidator
from infrafoundry.providers.proxmox.validators.storage_config_validator import (
    StorageConfigValidator,
)
from infrafoundry.providers.proxmox.validators.storage_validator import StorageValidator
from infrafoundry.providers.proxmox.validators.template_config_validator import (
    TemplateConfigValidator,
)
from infrafoundry.providers.proxmox.validators.template_validator import TemplateValidator
from infrafoundry.providers.proxmox.validators.vm_config_validator import VMConfigValidator
from infrafoundry.providers.proxmox.validators.vmid_validator import VMIDValidator

__all__ = [
    "BackupConfigValidator",
    "ContainerConfigValidator",
    "CorosyncConfigValidator",
    "NetworkValidator",
    "NodeAddressConfigValidator",
    "NodeValidator",
    "NodeVlanConfigValidator",
    "SDNConfigValidator",
    "StorageConfigValidator",
    "StorageValidator",
    "TemplateConfigValidator",
    "TemplateValidator",
    "VMConfigValidator",
    "VMIDValidator",
]
