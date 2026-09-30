"""Pipeline tool grants use exact local registration IDs under scoped discovery."""
import uuid
from types import SimpleNamespace

from motoro.mcp.registry import MCPServerRegistry
from memstara.pipeline.core import tools_for


def test_local_tools_survive_scoped_discovery_without_other_owner_access():
    registry = MCPServerRegistry()
    def add(name, owner=None, system=False):
        key = uuid.uuid4()
        tool = SimpleNamespace(name='describe_dataset', description='Schema only', input_schema={},
                               title=None, output_schema=None, annotations=None)
        registry._servers[key] = SimpleNamespace(
            name=name, owner_id=owner, is_system=system,
            client=SimpleNamespace(connected=True, tools=[tool], instructions=None))
        return key
    local = add('memstara-data')
    add('memstara-data', owner=uuid.uuid4())
    add('unrelated')
    assert registry.get_all_tools() == []
    selected = tools_for(registry, {'memstara-data'}, only={'describe_dataset'})
    assert len(selected) == 1
    assert selected[0]['server_id'] == str(local)
    assert tools_for(registry, {'memstara-data'}, only={'slice_columns'}) == []
    assert tools_for(registry, {'missing'}) == []
