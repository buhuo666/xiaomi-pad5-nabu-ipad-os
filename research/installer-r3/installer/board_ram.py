from importlib.util import spec_from_file_location,module_from_spec
from pathlib import Path
def helper(name):
    path=Path(__file__).resolve().parents[1]/'tools'/(name+'.py')
    spec=spec_from_file_location('nabu_builtin_'+name,path);m=module_from_spec(spec);spec.loader.exec_module(m);return m
memory=helper('memory_profile')
adt=helper('make_nabu_adt')
