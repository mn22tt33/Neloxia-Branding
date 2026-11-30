import sys
sys.path.insert(0, r'C:\Users\HOSSAM\Desktop\QUIZORA')
from backend import qureo_solver

solver = qureo_solver.QureoSolver.__new__(qureo_solver.QureoSolver)
solver.answers = solver._load_answers()

key_90021 = solver._stored_key("90021")
print(f"Stored key for 90021 has {len(key_90021)} items:")
for k, v in list(key_90021.items())[:20]:
    if not str(k).startswith('_obj_'):
        print(f"  {k}: {repr(v)[:70]}")
