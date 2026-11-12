from typing import ClassVar, List, Optional, TypedDict, Union

from ssclient.base import BaseService, Payload, TaskIDWrap, with_return_task
from ssclient.network.network_id import NetworkId
from ssclient.network.tag import TagService
from ssclient.task_entities import TaskResourceType, task_resource_id


class PublicNetworkPoolItemEntity(TypedDict):
    prefix_length: int
    cluster_type_id: int
    free: int


class PublicNetworkEntity(TypedDict):
    id: str
    location_id: str
    network_type: str
    name: str
    description: str
    network_prefix: str
    mask: int
    prefix_length: int
    gateway: str
    server_ids: List[str]
    gateway_ids: List[str]
    used_ips: List[str]
    state: str
    created: str
    tags: List[str]


_PUBLIC_NETWORK_FIELD = 'public_network'


class PublicNetworkTagService(TagService):
    _path: ClassVar[str] = 'api/v1/networks/public/{network_id}/tags'


class PublicNetworkService(BaseService):
    _path: ClassVar[str] = 'api/v1/networks/public'

    async def create(
        self,
        *,
        location_id: str,
        prefix_length: int,
        name: str,
        cluster_type_id: Optional[int] = None,
        description: Optional[str] = None,
        wait: bool = False,
    ) -> Union[TaskIDWrap, PublicNetworkEntity]:
        payload: Payload = {
            'location_id': location_id,
            'prefix_length': prefix_length,
            'name': name,
        }
        if cluster_type_id is not None:
            payload['cluster_type_id'] = cluster_type_id
        if description is not None:
            payload['description'] = description
        task_wrap: TaskIDWrap = await self._http_client.post(path=self.path, payload=payload)
        if wait:
            task = await self._wait_task_completion(self._task_id(task_wrap))
            return await self._read(task_resource_id(task, TaskResourceType.network))
        return task_wrap

    async def get(self, network_id: NetworkId) -> PublicNetworkEntity:
        return await self._read(network_id.value)

    async def list(self) -> List[PublicNetworkEntity]:
        networks_resp = await self._http_client.get(self.path)
        return networks_resp['public_networks']

    async def delete(self, network_id: NetworkId, wait: bool = False) -> Optional[TaskIDWrap]:
        path = with_return_task(self._make_path(network_id.value))
        task_wrap: TaskIDWrap = await self._http_client.delete(path)
        if wait:
            await self._wait_task_completion(self._task_id(task_wrap))
            return None
        return task_wrap

    def tags(self, network_id: NetworkId) -> PublicNetworkTagService:
        return PublicNetworkTagService(self._http_client, network_id)

    async def _read(self, raw_network_id: str) -> PublicNetworkEntity:
        network_resp = await self._http_client.get(self._make_path(raw_network_id))
        return network_resp[_PUBLIC_NETWORK_FIELD]
