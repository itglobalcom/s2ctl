from dataclasses import dataclass
from typing import ClassVar, List, Optional, Sequence, TypedDict, Union

from ssclient.base import BaseService, Payload, TaskIDWrap, with_return_task
from ssclient.network.network_id import NetworkId
from ssclient.ports import HttpClientPort
from ssclient.server.server_id import ServerId
from ssclient.task_entities import TaskResourceType, task_resource_id


class NicEntity(TypedDict):
    id: int
    server_id: str
    mac: str
    ip_address: str
    ip_addresses: List[str]
    mask: int
    bandwidth_mbps: int


@dataclass(frozen=True)
class PublicNicCreationData(object):
    """Интерфейс заказываемого сервера в общей публичной сети."""

    bandwidth_mbps: int
    ip_address_count: Optional[int] = None

    def payload(self) -> Payload:
        nic_payload: Payload = {'bandwidth_mbps': self.bandwidth_mbps}
        if self.ip_address_count is not None:
            nic_payload['ip_address_count'] = self.ip_address_count
        return nic_payload


@dataclass(frozen=True)
class ProjectNicCreationData(object):
    """Интерфейс заказываемого сервера в сети проекта; `None` в `ip_addresses` — адрес назначит платформа."""

    network_id: NetworkId
    ip_addresses: Sequence[Optional[str]] = ()

    def payload(self) -> Payload:
        nic_payload: Payload = {'network_id': self.network_id.value}
        if self.ip_addresses:
            nic_payload['ip_addresses'] = list(self.ip_addresses)
        return nic_payload


NicCreationData = Union[PublicNicCreationData, ProjectNicCreationData]


class NicService(BaseService):
    _path: ClassVar[str] = 'api/v1/servers/{server_id}/nics'

    def __init__(self, http_client: HttpClientPort, server_id: ServerId) -> None:
        super().__init__(http_client, {'server_id': server_id.value})

    async def create(
        self,
        *,
        network_id: Optional[NetworkId],
        bandwidth: Optional[int],
        ip_addresses: Sequence[Optional[str]] = (),
        ip_address_count: Optional[int] = None,
        wait: bool = False,
    ) -> Union[TaskIDWrap, NicEntity]:
        payload: Payload = {
            'network_id': network_id.value if network_id else None,
            'bandwidth_mbps': bandwidth,
        }
        payload.update(_addresses_payload(ip_addresses, ip_address_count))
        task_wrap: TaskIDWrap = await self._http_client.post(path=self.path, payload=payload)
        if wait:
            task = await self._wait_task_completion(self._task_id(task_wrap))
            return await self.get(int(task_resource_id(task, TaskResourceType.nic)))

        return task_wrap

    async def get(self, nic_id: int) -> NicEntity:
        path = self._make_path(str(nic_id))
        nic_resp = await self._http_client.get(path)
        return nic_resp['nic']

    async def list(self) -> List[NicEntity]:
        nics_resp = await self._http_client.get(self.path)
        return nics_resp['nics']

    async def update(
        self,
        nic_id: int,
        *,
        bandwidth_mbps: Optional[int] = None,
        ip_addresses: Sequence[Optional[str]] = (),
        ip_address_count: Optional[int] = None,
        wait: bool = False,
    ) -> Union[TaskIDWrap, NicEntity]:
        path = self._make_path(str(nic_id))
        payload: Payload = {}
        if bandwidth_mbps is not None:
            payload['bandwidth_mbps'] = bandwidth_mbps
        payload.update(_addresses_payload(ip_addresses, ip_address_count))
        task_wrap: TaskIDWrap = await self._http_client.put(path=path, payload=payload)
        if wait:
            await self._wait_task_completion(self._task_id(task_wrap))
            return await self.get(nic_id)
        return task_wrap

    async def delete(self, nic_id: int, wait: bool = False) -> Optional[TaskIDWrap]:
        path = with_return_task(self._make_path(str(nic_id)))
        task_wrap: TaskIDWrap = await self._http_client.delete(path)
        if wait:
            await self._wait_task_completion(self._task_id(task_wrap))
            return None
        return task_wrap


def _addresses_payload(
    ip_addresses: Sequence[Optional[str]], ip_address_count: Optional[int],
) -> Payload:
    """Адреса интерфейса; `None` на позиции `ip_addresses` — адрес назначит платформа."""
    payload: Payload = {}
    if ip_addresses:
        payload['ip_addresses'] = list(ip_addresses)
    if ip_address_count is not None:
        payload['ip_address_count'] = ip_address_count
    return payload
