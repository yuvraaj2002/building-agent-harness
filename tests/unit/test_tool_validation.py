from inspect import Parameter, signature
from unittest.mock import Mock

import pytest
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from harness.tools import ToolRegistry
from harness.types import ToolCall, ToolSpec


@pytest.fixture
def workspace_specs(tmp_path):
    return {spec.name: spec for spec in ToolRegistry.with_workspace_tools(tmp_path).specs()}


def test_all_builtin_tool_schemas_match_handlers(tmp_path):
    specs = ToolRegistry.with_workspace_tools(tmp_path, allow_edits=True).specs()
    assert len(specs) == 10
    for spec in specs:
        Draft202012Validator.check_schema(spec.parameters)
        assert spec.parameters['type'] == 'object', spec.name
        assert spec.parameters['additionalProperties'] is False, spec.name
        assert callable(spec.handler), spec.name
        params = signature(spec.handler).parameters
        assert set(spec.parameters['properties']) == set(params), spec.name
        assert set(spec.parameters.get('required', [])) == {
            name for name, param in params.items() if param.default is Parameter.empty
        }, spec.name


@pytest.mark.parametrize(('name', 'arguments'), [
    ('read_file', {}),
    *[('list_files', {'offset': value}) for value in (-1, True, 1.5, '2', None)],
    *[('list_files', {'limit': value}) for value in (0, 101, True, 1.5, '2', None)],
    *[('read_file', {'path': 'a', key: value})
      for key in ('start_line', 'end_line')
      for value in (0, -1, True, 1.5, '2', None, 1_000_001)],
    *[('search_files', {'pattern': 'x', 'offset': value})
      for value in (-1, True, 1.5, '2', None)],
    ('search_files', {}),
    ('read_file', {'path': None}),
    ('read_file', {'path': 123}),
    ('list_files', {'path': []}),
    ('read_file', {'path': ''}),
    ('list_files', {'path': 'x' * 4097}),
    ('search_files', {'pattern': ''}),
    ('search_files', {'pattern': 'x' * 4097}),
    ('read_file', {'path': 'a', 'max_bytes': True}),
    ('read_file', {'path': 'a', 'max_bytes': 1.0}),
    ('read_file', {'path': 'a', 'max_bytes': '10'}),
    ('read_file', {'path': 'a', 'max_bytes': 0}),
    ('read_file', {'path': 'a', 'max_bytes': -1}),
    ('read_file', {'path': 'a', 'max_bytes': 50001}),
    ('git_diff', {'staged': 'false'}),
    ('git_diff', {'staged': 1}),
    ('git_diff', {'max_bytes': 50001}),
    ('search_files', {'pattern': 'x', 'max_matches': False}),
    ('search_files', {'pattern': 'x', 'max_matches': 1.5}),
    ('search_files', {'pattern': 'x', 'max_matches': 0}),
    ('search_files', {'pattern': 'x', 'max_matches': 51}),
    *[(name, {'unexpected': 'value'}) for name in
      ('list_files', 'git_diff')],
    ('read_file', {'path': 'a', 'unexpected': True}),
    ('search_files', {'pattern': 'x', 'unexpected': True}),
])
def test_invalid_arguments_never_reach_handler(workspace_specs, name, arguments):
    spec = workspace_specs[name]
    handler = Mock(side_effect=AssertionError('handler must not run'))
    registry = ToolRegistry()
    registry.register(ToolSpec(name, spec.description, spec.parameters, handler))

    result = registry.execute(ToolCall(id='invalid', name=name, arguments=arguments))

    assert result.tool_call_id == 'invalid'
    assert result.result is None
    assert result.error.startswith('invalid arguments')
    handler.assert_not_called()


@pytest.mark.parametrize(('name', 'arguments'), [
    ('list_files', {}),
    ('list_files', {'offset': 0, 'limit': 1}),
    ('list_files', {'offset': 1000, 'limit': 100}),
    ('git_diff', {}),
    ('git_diff', {'staged': False, 'max_bytes': 1}),
    ('git_diff', {'staged': True, 'max_bytes': 50000}),
    ('read_file', {'path': 'a'}),
    ('read_file', {'path': 'a', 'max_bytes': 1}),
    ('read_file', {'path': 'a', 'start_line': 1, 'end_line': 1_000_000}),
    ('search_files', {'pattern': 'x', 'offset': 0}),
    ('search_files', {'pattern': 'x', 'offset': 1_000_001}),
    ('read_file', {'path': 'a', 'max_bytes': 50000}),
    ('search_files', {'pattern': 'x'}),
    ('search_files', {'pattern': 'x', 'max_matches': 1}),
    ('search_files', {'pattern': 'x', 'max_matches': 50}),
])
def test_valid_arguments_reach_handler_unchanged(workspace_specs, name, arguments):
    spec = workspace_specs[name]
    handler = Mock(return_value='ok')
    registry = ToolRegistry()
    registry.register(ToolSpec(name, spec.description, spec.parameters, handler))

    result = registry.execute(ToolCall(id='valid', name=name, arguments=arguments))

    assert result.error is None
    assert result.result == 'ok'
    handler.assert_called_once_with(**arguments)


def test_registry_rejects_invalid_schema():
    registry = ToolRegistry()
    with pytest.raises(SchemaError):
        registry.register(ToolSpec('broken', '', {'type': 'invalid'}, Mock()))


def test_unknown_tool_is_rejected():
    result = ToolRegistry().execute(ToolCall(id='unknown', name='shell'))
    assert result.tool_call_id == 'unknown'
    assert 'unknown tool' in result.error
