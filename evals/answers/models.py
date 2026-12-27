from evals.answers.check import connection

if __name__=="__main__":
    print(sorted(m.id for m in connection(True).models.list().data))
