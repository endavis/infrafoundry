"""InfraFoundry Providers Package."""

from infrafoundry.providers.acme import AcmeProvider
from infrafoundry.providers.aiqum import AiqumProvider
from infrafoundry.providers.aws import AWSProvider
from infrafoundry.providers.esxi import EsxiProvider
from infrafoundry.providers.host import HostProvider
from infrafoundry.providers.kubernetes import KubernetesProvider
from infrafoundry.providers.mikrotik import MikroTikProvider
from infrafoundry.providers.oci import OCIProvider
from infrafoundry.providers.ontap import OntapProvider
from infrafoundry.providers.openwrt import OpenWrtProvider
from infrafoundry.providers.opnsense import OPNsenseProvider
from infrafoundry.providers.proxmox import ProxmoxProvider
from infrafoundry.providers.qnap import QnapProvider
from infrafoundry.providers.tailscale import TailscaleProvider

__all__ = [
    "AWSProvider",
    "AcmeProvider",
    "AiqumProvider",
    "EsxiProvider",
    "HostProvider",
    "KubernetesProvider",
    "MikroTikProvider",
    "OCIProvider",
    "OPNsenseProvider",
    "OntapProvider",
    "OpenWrtProvider",
    "ProxmoxProvider",
    "QnapProvider",
    "TailscaleProvider",
]
