from pathlib import Path
from unicodedata import normalize
import ast,sys
def get(path,name,scope):
    n=next(n for n in ast.parse(Path(path).read_text(encoding="utf-8")).body if getattr(n,"name","")==name)
    exec(compile(ast.Module(body=[n],type_ignores=[]),path,"exec"),scope)
    return scope[name]
parse=get(sys.argv[2],"parse_search_query",{})
find=get(sys.argv[1],"search_all_stories",dict(parse_search_query=parse,normalize=normalize))
prefix=("маяк в темноте " * 20)[:200]
data={"A":{"messages":[{"role":"user","content":prefix+" верное продолжение"},
                       {"role":"assistant","content":prefix+" другой конец"}]}}
assert not find(data,prefix+" несуществующий конец"),"Truncated query returned unrelated stories"
assert len(find(data,prefix))==2
query=("role:игрок "+prefix)[:200]
assert [row[2] for row in find(data,query)]==["user"]
assert not find(data,query+" лишнее")
assert not find(data,"role:unknown маяк")
assert len(find(data,"маяк"))==2
print("6/6: exact bounds, no prefix false hit, valid role and Cyrillic preserved")
