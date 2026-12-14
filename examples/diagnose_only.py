spec()
if build():
    if not test():
        boundary()
        history()
else:
    diagnose()
review()
