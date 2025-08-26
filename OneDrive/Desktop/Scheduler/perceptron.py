import numpy as np
import matplotlib.pyplot as plt

# Input (XOR truth table)
x = np.array([
    [0, 0],
    [0, 1],
    [1, 0],
    [1, 1]
])
# Output (AND gate)
y = np.array([0, 0, 0, 1])

# Initialize weights and bias
lr = 1
w1 = 0
w2 = 0
bias = 0
epochs = 10  # Looping 10 times for clearer error plotting

# Activation function (Step function)
def activation(n):
    return 1 if n >= 0 else 0

error_rate = []

# Training loop
for epoch in range(epochs):
    total_error = 0
    for i in range(len(x)):
        z = (x[i][0] * w1) + (x[i][1] * w2) + bias
        predict = activation(z)
        error = y[i] - predict
        total_error += abs(error)

        # Weight and bias update
        w1 += lr * error * x[i][0]
        w2 += lr * error * x[i][1]
        bias += lr * error

    error_rate.append(total_error)

# Plot error rate across epochs
plt.plot(range(epochs), error_rate, marker='o')
plt.title("Error per Epoch")
plt.xlabel("Epoch")
plt.ylabel("Total Error")
plt.grid(True)
plt.show()
