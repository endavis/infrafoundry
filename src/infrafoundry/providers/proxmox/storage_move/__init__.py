"""Moving and removing NFS and CIFS storages of a Proxmox cluster (#2189).

Proxmox fixes the server and export or share of a storage when it is created, so a change is a
delete and a create, and deleting the entry does not unmount it. ``StorageMoveManager``
refuses a storage that guests use, disables the old entry and unmounts it on the nodes before
Terraform replaces or destroys it, and checks the mounts afterwards.
"""
