import torch
from torch import nn


class Encoder(nn.Module):
    def __init__(self, input_dim, output_dim):
        super().__init__()
        self.encode = nn.Sequential(
            nn.Linear(input_dim, 128),
            nn.GELU(),
            nn.Linear(128, 64),
            nn.GELU(),
            nn.Linear(64, output_dim),
        )

    def forward(self, x):
        return self.encode(x)
    
class Decoder(nn.Module):
    def __init__(self, input_dim, output_dim):
        super().__init__()
        self.decode = nn.Linear(input_dim, output_dim)

    def forward(self, x):
        return self.decode(x)
    


class AutoEncoder(nn.Module):
    def __init__(self, input_dim, latent_dim):
        super().__init__()
        self.encoder = Encoder(input_dim, latent_dim)
        self.decoder = Decoder(latent_dim, input_dim)

    def forward(self, x):
        z = self.encoder(x)
        recon = self.decoder(z)
        return z, recon

class MultiModalAutoEncoder(nn.Module):
    def __init__(self, input_dims, latent_dim):
        super().__init__()
        self.ae_net = nn.ModuleDict({
            key: AutoEncoder(input_dim, latent_dim) for key, input_dim in input_dims.items()
        })

    def forward(self, x):
        z_dict = {}
        recon_dict = {}
        for key, ae in self.ae_net.items():
            z, recon = ae(x[key])
            z_dict[key] = z
            recon_dict[key] = recon
        return z_dict, recon_dict