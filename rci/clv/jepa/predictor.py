"""Fixed-feature online baseline, not a pretrained JEPA encoder."""
from math import isfinite


class Predictor:
    def __init__(self, rate=0.05):
        if not 0 < rate <= 1:
            raise ValueError("rate")
        self.rate = rate
        self.delta = None

    def predict(self, features):
        x = tuple(map(float, features))
        if not x or not all(map(isfinite, x)):
            raise ValueError("features")
        if self.delta is None:
            return x
        if len(x) != len(self.delta):
            raise ValueError("dimension")
        return tuple(a+b for a, b in zip(x, self.delta))

    def update(self, features, target):
        x, y = tuple(features), tuple(target)
        guess = self.predict(x)
        if len(y) != len(x) or not all(map(isfinite, y)):
            raise ValueError("target")
        self.delta = tuple(p-a+self.rate*(b-p) for a,b,p in zip(x,y,guess))


if __name__ == "__main__":
    model = Predictor()
    for i in range(100):
        model.update([i], [i+1])
    for slope in (1, -1):
        errors = [(model.predict([i])[0] - (i+slope))**2 for i in range(200, 220)]
        mse = sum(errors)/len(errors)
        print("slope", slope, "predictor MSE", mse, "persistence MSE", slope**2)
        assert (mse < slope**2) == (slope == 1)

    from .evaluate import check
    check()
