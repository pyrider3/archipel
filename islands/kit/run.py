"""run.py PROGRAM [ARGUMENT...]: start one of our programs from its compiled code.

Python keeps the compiled code of what is imported, but not of the program itself: that is compiled anew at every start,
which leaves up to 9 MB behind in every island for as long as it runs. This keeps it like that of any other module.
"""
import os
import sys
from importlib.machinery import SourceFileLoader

sys.argv = sys.argv[1:]
path = os.path.abspath(sys.argv[0])
sys.path[0] = os.path.dirname(path)
code = SourceFileLoader('__main__', path).get_code('__main__')
main = sys.modules['__main__'].__dict__
for name in ('os', 'SourceFileLoader', '__cached__', 'name'):
    main.pop(name, None)
main.update(__file__=path, __doc__=None)
del path, main
exec(code)
