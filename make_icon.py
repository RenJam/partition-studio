"""Génère l'icône de l'application Partition Studio (usage interne de build)."""
from PIL import Image, ImageDraw

S = 256
img = Image.new("RGBA", (S, S), (24, 28, 40, 255))
d = ImageDraw.Draw(img)
# portées
for y in range(88, 176, 24):
    d.line([(32, y), (224, y)], fill=(230, 232, 240, 255), width=3)
# note : tête + hampe + drapeau
d.ellipse([96, 128, 136, 160], fill=(120, 190, 255, 255))
d.line([(136, 144), (136, 72)], fill=(120, 190, 255, 255), width=8)
d.line([(136, 72), (168, 96)], fill=(120, 190, 255, 255), width=8)
img.save("image/app-icon.png")
img.save("image/app-icon.ico",
         sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("icône OK")