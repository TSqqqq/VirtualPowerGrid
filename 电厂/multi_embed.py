import os
os.environ['CUDA_VISIBLE_DEVICES'] = '5'
from architecture.module import MultiModalAutoEncoder
from utils.data_helper import DataHelper, MultiModalDataCollator
from tqdm import tqdm
import torch, json

def rank_fn(sim, margin=0.1):

    B = sim.size(0)

    pos = sim.diag().unsqueeze(1)      # [B,1]

    loss_matrix = torch.relu(
        margin - pos + sim
    )

    mask = ~torch.eye(
        B,
        dtype=torch.bool,
        device=sim.device
    )

    loss = loss_matrix[mask].mean()

    return loss

def nce_fn(sim, tau=0.1):
    loss = 0.0

    labels = torch.arange(
        sim.size(0),
        device=sim.device
    )

    loss += torch.nn.functional.cross_entropy(
        sim / tau,
        labels
    )

    return loss

def compute_loss(batch, z_dict, recon_dict):
    # 计算重构损失
    recon_loss = 0
    recon_fn = torch.nn.MSELoss()
    for key in recon_dict.keys():
        recon_loss += recon_fn(recon_dict[key], batch[key])


    # 归一化z_dict中的向量
    z_dict = {k: torch.nn.functional.normalize(v, p=2, dim=-1) for k, v in z_dict.items()}
    # 计算rank loss
    rank_loss = 0
    keys = list(z_dict.keys())
    for i in range(len(keys)):
        for j in range(i+1, len(keys)):
            sim_mat = z_dict[keys[i]] @ z_dict[keys[j]].T
            # rank_loss += nce_fn(sim_mat)  # 计算相似度矩阵
            rank_loss += rank_fn(sim_mat)
    rank_loss /= len(keys)
    

    loss = recon_loss + rank_loss
    loss_dict = {
        "recon_loss": recon_loss.item(),
        "rank_loss": rank_loss.item()
    }

    return loss, loss_dict

def train_one_epoch(model, data_loader, optimizer, device, epoch):
    model.train()

    total_loss = 0

    pbar = tqdm(data_loader, desc=f"Epoch {epoch}")

    for step, batch in enumerate(pbar):

        # ====== move to device ======
        batch = {k: v.to(device) for k, v in batch.items()}

        # ====== forward ======
        z_dict, recon_dict = model(batch)

        # ====== loss ======
        loss, loss_dict = compute_loss(batch, z_dict, recon_dict)

        # ====== backward ======
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()

        total_loss += loss.item()

        # ====== tqdm log ======
        pbar.set_postfix(loss_dict)

    return total_loss / len(data_loader)

def evaluate(model, data_loader, device):
    model.eval()

    total_loss = 0

    for step, batch in enumerate(data_loader):

        # ====== move to device ======
        batch = {k: v.to(device) for k, v in batch.items()}

        # ====== forward ======
        z_dict, recon_dict = model(batch)

        # ====== loss ======
        loss, _ = compute_loss(batch, z_dict, recon_dict)

        total_loss += loss.item()

    return total_loss / len(data_loader)


def main():
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    # 加载数据
    kg = DataHelper.load_kg_data('grid_kg.json')
    # 获取训练数据
    data = DataHelper.prepare_data(kg)
    # 数据预处理
    data = DataHelper.preprocess_data(data)
    # 处理为datasets
    data_set = DataHelper.to_dataset(data)

    # 初始化多模态自编码器
    demo_x = data_set['train'][0]
    input_dims = {
        'event': len(demo_x['event']), 
        'charger': len(demo_x['charger']), 
        'station': len(demo_x['station']), 
        # 'vehicle': len(demo_x['vehicle']), 
        # 'carbon': len(demo_x['carbon'])
    }
    multi_ae = MultiModalAutoEncoder(input_dims, latent_dim=64).to(device=device)

    data_collator = MultiModalDataCollator()
    train_loader = torch.utils.data.DataLoader(
        data_set["train"],
        batch_size=32,
        shuffle=True,
        collate_fn=data_collator
    )

    val_loader = torch.utils.data.DataLoader(
        data_set["val"],
        batch_size=32,
        shuffle=False,
        collate_fn=data_collator
    )

    # 优化器
    optimizer = torch.optim.AdamW(multi_ae.parameters(), lr=1e-3, weight_decay=1e-3)

    # 迭代优化
    EPOCHS = 200
    best_val = float("inf")
    metric_history = {
        "train_loss": [],
        "val_loss": []
    }
    for epoch in range(EPOCHS):

        train_loss = train_one_epoch(
            multi_ae, train_loader, optimizer, device, epoch
        )
        metric_history["train_loss"].append(train_loss)

        val_loss = 0.0
        val_loss = evaluate(
            multi_ae, val_loader, device
        )
        metric_history["val_loss"].append(val_loss)

        print(f"[Epoch {epoch}] train_loss={train_loss:.6f} val_loss={val_loss:.6f}")

        # ====== save best model ======
        if val_loss < best_val:
            best_val = val_loss
            torch.save(multi_ae.state_dict(), "best_model.pt")
            print("✔ Saved best model")

    json.dump(metric_history, open("metric_history.json", "w"), indent=4)
        






if __name__ == "__main__":
    main()