import importlib.machinery,importlib.util,sys
def ritz_path(proj):
    l=importlib.machinery.SourceFileLoader('rz0m','./rz0'); s=importlib.util.spec_from_loader('rz0m',l); m=importlib.util.module_from_spec(s); sys.modules['rz0m']=m; l.exec_module(m)
    return m.child_env(proj)['RITZ_PATH']
if __name__=='__main__': print(ritz_path(sys.argv[1]))
