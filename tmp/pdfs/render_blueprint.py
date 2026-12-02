from pathlib import Path
import pypdfium2 as pdfium
from PIL import Image, ImageDraw
source = Path(r"D:\syam-images\Syamz_Garage_Platform_Blueprint.pdf")
out = Path(r"tmp\pdfs")
doc = pdfium.PdfDocument(source)
thumbs = []
for index in range(len(doc)):
    image = doc[index].render(scale=0.7).to_pil().convert("RGB")
    image.thumbnail((440, 585))
    tile = Image.new("RGB", (460, 625), "white")
    tile.paste(image, ((460 - image.width) // 2, 26))
    ImageDraw.Draw(tile).text((12, 7), f"Page {index + 1}", fill="black")
    thumbs.append(tile)
contact = Image.new("RGB", (460 * 4, 625 * 2), (230, 230, 230))
for index, image in enumerate(thumbs):
    contact.paste(image, ((index % 4) * 460, (index // 4) * 625))
contact.save(out / "overview.png")
print("rendered", len(doc), "pages")
