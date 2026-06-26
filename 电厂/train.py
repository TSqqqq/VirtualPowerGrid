import torch

import torch
import torch.nn as nn
import torch.nn.functional as F


# ============================================================
# 1. 基础 MLP Encoder
# ============================================================

class MLPEncoder(nn.Module):
    def __init__(self,
                 input_dim,
                 hidden_dim=128,
                 embed_dim=64,
                 dropout=0.1):
        super().__init__()

        self.encoder = nn.Sequential(
            nn.Linear(input_dim, hidden_dim),
            nn.ReLU(),
            nn.Dropout(dropout),

            nn.Linear(hidden_dim, hidden_dim),
            nn.ReLU(),
            nn.Dropout(dropout),

            nn.Linear(hidden_dim, embed_dim)
        )

    def forward(self, x):
        return self.encoder(x)


# ============================================================
# 2. Projection Head
# ============================================================

class ProjectionHead(nn.Module):
    def __init__(self,
                 embed_dim=64,
                 proj_dim=64):
        super().__init__()

        self.proj = nn.Sequential(
            nn.Linear(embed_dim, embed_dim),
            nn.ReLU(),
            nn.Linear(embed_dim, proj_dim)
        )

    def forward(self, x):
        z = self.proj(x)
        z = F.normalize(z, dim=-1)
        return z


# ============================================================
# 3. Decoder (Reconstruction)
# ============================================================

class Decoder(nn.Module):
    def __init__(self,
                 embed_dim,
                 hidden_dim,
                 output_dim):
        super().__init__()

        self.decoder = nn.Sequential(
            nn.Linear(embed_dim, hidden_dim),
            nn.ReLU(),

            nn.Linear(hidden_dim, hidden_dim),
            nn.ReLU(),

            nn.Linear(hidden_dim, output_dim)
        )

    def forward(self, z):
        return self.decoder(z)


# ============================================================
# 4. 多模态 Embedding Framework
# ============================================================

class HeterogeneousEmbeddingFramework(nn.Module):
    def __init__(self,
                 vehicle_dim,
                 charger_dim,
                 station_dim,
                 event_dim,
                 carbon_dim,
                 hidden_dim=128,
                 embed_dim=64,
            self.lambda_rec * loss_rec +import torch
import torch.nn as nn
import torch.nn.functional as F


# ============================================================
# 1. 基础 MLP Encoder
# ============================================================

class MLPEncoder(nn.Module):
    def __init__(self,
                 input_dim,
                 hidden_dim=128,
                 embed_dim=64,
                 dropout=0.1):
        super().__init__()

        self.encoder = nn.Sequential(
            nn.Linear(input_dim, hidden_dim),
            nn.ReLU(),
            nn.Dropout(dropout),

            nn.Linear(hidden_dim, hidden_dim),
            nn.ReLU(),
            nn.Dropout(dropout),

            nn.Linear(hidden_dim, embed_dim)
        )

    def forward(self, x):
        return self.encoder(x)


# ============================================================
# 2. Projection Head
# ============================================================

class ProjectionHead(nn.Module):
    def __init__(self,
                 embed_dim=64,
                 proj_dim=64):
        super().__init__()

        self.proj = nn.Sequential(
            nn.Linear(embed_dim, embed_dim),
            nn.ReLU(),
            nn.Linear(embed_dim, proj_dim)
        )

    def forward(self, x):
        z = self.proj(x)
        z = F.normalize(z, dim=-1)
        return z


# ============================================================
# 3. Decoder (Reconstruction)
# ============================================================

class Decoder(nn.Module):
    def __init__(self,
                 embed_dim,
                 hidden_dim,
                 output_dim):
        super().__init__()

        self.decoder = nn.Sequential(
            nn.Linear(embed_dim, hidden_dim),
            nn.ReLU(),

            nn.Linear(hidden_dim, hidden_dim),
            nn.ReLU(),

            nn.Linear(hidden_dim, output_dim)
        )

    def forward(self, z):
        return self.decoder(z)


# ============================================================
# 4. 多模态 Embedding Framework
# ============================================================

class HeterogeneousEmbeddingFramework(nn.Module):
    def __init__(self,
                 vehicle_dim,
                 charger_dim,
                 station_dim,
                 event_dim,
                 carbon_dim,
                 hidden_dim=128,
                 embed_dim=64,
            self.lambda_rec * loss_rec +


# ============================================================
# 7. Total Loss
# ============================================================

class TotalLoss(nn.Module):
    def __init__(self,
                 lambda_rec=1.0,
                 lambda_con=0.1,
                 temperature=0.1):

        super().__init__()

        self.lambda_rec = lambda_rec
        self.lambda_con = lambda_con

        self.contrastive_loss = InfoNCELoss(temperature)

    def forward(self,
                outputs,
                vehicle_x,
                charger_x,
                station_x,
                event_x,
                carbon_x):

        # ====================================================
        # Reconstruction Loss
        # ====================================================

        loss_rec = 0

        loss_rec += reconstruction_loss(
            vehicle_x,
            outputs['vehicle_recon']
        )

        loss_rec += reconstruction_loss(
            charger_x,
            outputs['charger_recon']
        )

        loss_rec += reconstruction_loss(
            station_x,
            outputs['station_recon']
        )

        loss_rec += reconstruction_loss(
            event_x,
            outputs['event_recon']
        )

        loss_rec += reconstruction_loss(
            carbon_x,
            outputs['carbon_recon']
        )

        # ====================================================
        # Contrastive Loss
        # ====================================================

        # Vehicle <-> Charger
        loss_vc = self.contrastive_loss(
            outputs['vehicle_embed'],
            outputs['charger_embed']
        )

        # Charger <-> Station
        loss_cs = self.contrastive_loss(
            outputs['charger_embed'],
            outputs['station_embed']
        )

        # Station <-> Carbon
        loss_sc = self.contrastive_loss(
            outputs['station_embed'],
            outputs['carbon_embed']
        )

        # Event <-> Vehicle
        loss_ev = self.contrastive_loss(
            outputs['event_embed'],
            outputs['vehicle_embed']
        )

        loss_con = (
            loss_vc +
            loss_cs +
            loss_sc +
            loss_ev
        ) / 4

        total_loss = (
            self.lambda_rec * loss_rec +
            self.lambda_con * loss_con
        )

        return total_loss