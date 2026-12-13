"""Train a four-state causal pose head from verified ChronoPose feature caches."""
import json
from pathlib import Path

import numpy as np
import torch
from torch import nn

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data/four-actions/temporal"
OUT = ROOT / "data/four-actions"
LABELS = ["standing", "sitting", "walking", "lying"]



def load(split, device):
    with np.load(CACHE / f"{split}.npz") as data:
        x = data["x"]
        target = data["y"]
    return torch.as_tensor(x, device=device), torch.as_tensor(target, device=device)


def metrics(model, data):
    x, y = data
    with torch.inference_mode():
        pred = torch.cat([model(row.float()).argmax(1) for row in x.split(4096)])
    cm = torch.bincount(y * 4 + pred, minlength=16).reshape(4, 4).cpu().numpy()
    tp = cm.diagonal()
    return dict(frames=int(cm.sum()), accuracy=float(tp.sum()/cm.sum()),
                recall=(tp/cm.sum(1)).tolist(),
                fpr=((cm.sum(0)-tp)/(cm.sum()-cm.sum(1))).tolist(), confusion=cm.tolist())


def main():
    OUT.mkdir(exist_ok=True)
    torch.manual_seed(2026)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    train = [load(s + "_train", device) for s in ("real", "syn")]
    valid = [load(s + "_val", device) for s in ("real", "syn")]
    model = nn.Sequential(nn.Linear(train[0][0].shape[1], 192), nn.ReLU(), nn.Dropout(.18),
                          nn.Linear(192, 96), nn.ReLU(), nn.Dropout(.12),
                          nn.Linear(96, 4)).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=.001)
    pools = [[torch.where(y == c)[0] for c in range(4)] for x, y in train]
    best = -float("inf")
    for epoch in range(60):
        model.train()
        for _ in range(90):
            batches = []
            targets = []
            for (x, y), classes in zip(train, pools):
                idx = torch.cat([pool[torch.randint(len(pool), (64,), device=device)] for pool in classes])
                batches.append(x[idx].float())
                targets.append(y[idx])
            loss = nn.functional.cross_entropy(model(torch.cat(batches)), torch.cat(targets))
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
        model.eval()
        real, syn = [metrics(model, data) for data in valid]
        score = real["accuracy"] - max(real["fpr"]) + .25 * (syn["accuracy"] - max(syn["fpr"]))
        if score > best:
            best = score
            selected = epoch
            weights = {k: v.detach().clone() for k, v in model.state_dict().items()}
        if epoch % 10 == 0:
            print(epoch, real["accuracy"], real["fpr"], flush=True)
    model.load_state_dict(weights)
    # Select a class prior correction on validation only. The real training
    # sampler is balanced while the four states have unequal deployment priors.
    with torch.inference_mode():
        val_logits = [torch.cat([model(x.float()) for x in inputs.split(4096)]).cpu().numpy()
                      for inputs, _ in valid]
    def objective(bias):
        score = 0.
        for weight, logits, (_, target) in zip((1., .25), val_logits, valid):
            y = target.cpu().numpy()
            pred = (logits + bias).argmax(1)
            cm = np.bincount(y*4+pred, minlength=16).reshape(4,4)
            tp = cm.diagonal()
            fpr = (cm.sum(0)-tp)/(cm.sum()-cm.sum(1))
            score += weight*(tp.sum()/cm.sum() - max(0., fpr.max()-.045))
        return score
    bias = np.zeros(4, np.float32)
    for step in (1., .5, .25):
        for k in range(4):
            direction = np.eye(4, dtype=np.float32)[k]
            bias = max([bias + step*i*direction for i in (0,-1,1,-2,2)], key=objective)
    with torch.no_grad():
        model[6].bias.add_(torch.as_tensor(bias, device=device))
    export = {}
    for i, layer in enumerate((model[0], model[3], model[6])):
        export[f"w{i}"] = layer.weight.detach().cpu().numpy().T
        export[f"b{i}"] = layer.bias.detach().cpu().numpy()
    np.savez(OUT/"four_actions.npz", **export)
    report = {name: metrics(model, load(name, device)) for name in
              ("real_val", "syn_val", "real_diagnostic", "syn_test")}
    (OUT/"report.json").write_text(json.dumps(dict(labels=LABELS, epoch=selected, metrics=report), indent=2))
    print(report, flush=True)


if __name__ == "__main__":
    main()
