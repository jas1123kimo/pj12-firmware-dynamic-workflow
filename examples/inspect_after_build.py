spec()
if not build():
    diagnose()
else:
    history()
    if not test():
        if boundary():
            repair()
            retest()
    integration()
review()
