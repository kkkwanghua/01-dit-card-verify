#!/usr/bin/env python3
"""
从SD卡图片中抠出SD卡，并生成带深蓝色背景的图标
"""
from PIL import Image
import os

# 加载原图
img_path = "/Users/admin/Documents/MRH/CodeBuddyCN/01-dit_card_verify/icon_assets/sdcard_source.png"
img = Image.open(img_path).convert("RGBA")

# 获取图片尺寸
width, height = img.size
print(f"原图尺寸: {width}x{height}")

# 找到SD卡的边界（通过alpha通道或颜色差异）
# 由于背景是白色，我们需要找到非白色区域
pixels = img.load()

# 找到SD卡的边界
left = width
right = 0
top = height
bottom = 0

for y in range(height):
    for x in range(width):
        r, g, b, a = pixels[x, y]
        # 如果不是白色背景（考虑一定容差）
        if not (r > 240 and g > 240 and b > 240):
            left = min(left, x)
            right = max(right, x)
            top = min(top, y)
            bottom = max(bottom, y)

print(f"SD卡边界: left={left}, right={right}, top={top}, bottom={bottom}")

# 裁剪SD卡
cropped = img.crop((left, top, right + 1, bottom + 1))
cropped.save("/Users/admin/Documents/MRH/CodeBuddyCN/01-dit_card_verify/icon_assets/sdcard_cropped.png")
print(f"裁剪后尺寸: {cropped.size}")

# 创建各种尺寸的图标
def create_icon_with_sdcard(sdcard_img, size):
    """创建指定尺寸的图标，将SD卡居中放置"""
    # 深蓝色背景（与02项目v1.1相同）
    bg_color = (30, 60, 114, 255)
    
    # 创建背景
    icon = Image.new("RGBA", (size, size), bg_color)
    
    # 调整SD卡大小（留出边距）
    margin = int(size * 0.15)
    max_size = size - 2 * margin
    
    # 保持宽高比缩放
    sd_width, sd_height = sdcard_img.size
    scale = min(max_size / sd_width, max_size / sd_height)
    new_width = int(sd_width * scale)
    new_height = int(sd_height * scale)
    
    resized_sd = sdcard_img.resize((new_width, new_height), Image.LANCZOS)
    
    # 居中放置
    x = (size - new_width) // 2
    y = (size - new_height) // 2
    
    # 粘贴SD卡（使用alpha通道）
    icon.paste(resized_sd, (x, y), resized_sd)
    
    return icon

# 创建iconset目录
iconset_dir = "/tmp/sdcard_iconset.iconset"
os.makedirs(iconset_dir, exist_ok=True)

# 生成各种尺寸
sizes = [
    ("icon_16x16.png", 16),
    ("icon_16x16@2x.png", 32),
    ("icon_32x32.png", 32),
    ("icon_32x32@2x.png", 64),
    ("icon_128x128.png", 128),
    ("icon_128x128@2x.png", 256),
    ("icon_256x256.png", 256),
    ("icon_256x256@2x.png", 512),
    ("icon_512x512.png", 512),
    ("icon_512x512@2x.png", 1024),
]

for filename, size in sizes:
    icon = create_icon_with_sdcard(cropped, size)
    icon.save(os.path.join(iconset_dir, filename))
    print(f"Created {filename} ({size}x{size})")

print(f"\n所有图标已创建在: {iconset_dir}")
