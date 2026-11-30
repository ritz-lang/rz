# A caught exception leaves a clean exit.
try:
    int("not a number")
except ValueError as error:
    print(type(error).__name__)
print("after")
