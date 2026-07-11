import json
import numpy as np
import matplotlib.pyplot as plt

# ======================
# Load Data
# ======================

with open("metric_history.json", "r") as f:
    data = json.load(f)

train_loss = np.array(data["train_loss"])
eval_loss = np.array(data["val_loss"])

epochs = np.arange(1, len(train_loss) + 1)

# ======================
# Plot
# ======================

plt.figure(figsize=(8, 5))

plt.plot(
    epochs,
    train_loss,
    linewidth=2.2,
    linestyle="-",
    label="Train Loss"
)

plt.plot(
    epochs,
    eval_loss,
    linewidth=2.2,
    linestyle="--",
    label="Validation Loss"
)

all_loss = np.concatenate([train_loss, eval_loss])

plt.ylim(
    all_loss.min() * 0.95,
    all_loss.max() * 1.05
)

# ======================
# Style
# ======================

plt.xlabel("Epoch", fontsize=14)
plt.ylabel("Loss", fontsize=14)

plt.xticks(fontsize=12)
plt.yticks(fontsize=12)

plt.grid(
    True,
    linestyle=":",
    linewidth=0.8,
    alpha=0.5
)

plt.legend(
    fontsize=12,
    frameon=False
)

plt.tight_layout()

# ======================
# Save
# ======================

plt.savefig(
    "loss_curve.pdf",
    dpi=600,
    bbox_inches="tight"
)

plt.savefig(
    "loss_curve.png",
    dpi=600,
    bbox_inches="tight"
)

# plt.show()