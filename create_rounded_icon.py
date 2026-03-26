#!/usr/bin/env python3
"""创建苹果风格圆角图标"""
from PIL import Image, ImageDraw, ImageFont
import os

DEEP_BLUE_BG = (30, 60, 114, 255)  # 与 06-PRRelink 当前深蓝底色一致

def create_rounded_rect_mask(size, radius):
    """创建圆角矩形遮罩"""
    mask = Image.new('L', size, 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle([(0, 0), size], radius=radius, fill=255)
    return mask

def create_icon(size):
    """创建单个尺寸的图标"""
    # 创建带透明背景的图像
    img = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    
    # 苹果风格圆角半径 (约22%的圆角)
    radius = int(size * 0.22)
    
    bg_layer = Image.new('RGBA', (size, size), DEEP_BLUE_BG)
    
    # 创建圆角矩形遮罩
    mask = create_rounded_rect_mask((size, size), radius)
    
    # 应用遮罩
    result = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    result.paste(bg_layer, mask=mask)
    
    # 绘制SD卡图标
    draw = ImageDraw.Draw(result)
    
    # SD卡形状
    card_margin = int(size * 0.18)
    card_width = size - 2 * card_margin
    card_height = int(size * 0.65)
    card_x = card_margin
    card_y = int(size * 0.15)
    card_radius = int(size * 0.06)
    
    # SD卡主体 (白色)
    # 先绘制圆角矩形
    card_img = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    card_draw = ImageDraw.Draw(card_img)
    card_draw.rounded_rectangle(
        [(card_x, card_y), (card_x + card_width, card_y + card_height)],
        radius=card_radius,
        fill=(255, 255, 255, 240)
    )
    
    # 切角 (右上角)
    cut_size = int(card_width * 0.25)
    cut_points = [
        (card_x + card_width - cut_size, card_y),
        (card_x + card_width, card_y),
        (card_x + card_width, card_y + cut_size)
    ]
    card_draw.polygon(cut_points, fill=(0, 0, 0, 0))
    
    result = Image.alpha_composite(result, card_img)
    draw = ImageDraw.Draw(result)
    
    # SD卡上的标签区域
    label_margin = int(card_width * 0.12)
    label_y = card_y + int(card_height * 0.2)
    label_height = int(card_height * 0.4)
    draw.rounded_rectangle(
        [(card_x + label_margin, label_y), 
         (card_x + card_width - label_margin, label_y + label_height)],
        radius=int(size * 0.02),
        fill=(200, 200, 200, 180)
    )
    
    # 添加验证勾选标记
    check_size = int(size * 0.25)
    check_x = size // 2 - check_size // 2
    check_y = int(size * 0.58)
    
    # 绿色圆形背景
    circle_radius = int(check_size * 0.7)
    circle_x = size // 2
    circle_y = check_y + check_size // 2
    
    # 绘制绿色渐变圆
    for r in range(circle_radius, 0, -1):
        ratio = r / circle_radius
        green_val = int(180 + (1 - ratio) * 60)
        alpha = int(220 + (1 - ratio) * 35)
        draw.ellipse(
            [(circle_x - r, circle_y - r), (circle_x + r, circle_y + r)],
            fill=(50, green_val, 80, alpha)
        )
    
    # 绘制白色勾选
    check_points = []
    check_width = int(circle_radius * 0.5)
    check_height = int(circle_radius * 0.7)
    
    # 勾选路径
    start_x = circle_x - check_width // 2
    start_y = circle_y
    
    # 绘制粗勾选线
    line_width = max(2, int(size * 0.04))
    
    # 勾选的两段
    p1 = (start_x, start_y)
    p2 = (start_x + check_width // 3, start_y + check_height // 2)
    p3 = (start_x + check_width, start_y - check_height // 4)
    
    draw.line([p1, p2], fill=(255, 255, 255, 255), width=line_width)
    draw.line([p2, p3], fill=(255, 255, 255, 255), width=line_width)
    
    return result

def main():
    """生成所有尺寸的图标并创建 icns"""
    output_icns = '/Users/admin/Documents/MRH/CodeBuddyCN/01-dit_card_verify/icon_rounded.icns'
    png_path = '/Users/admin/Documents/MRH/CodeBuddyCN/01-dit_card_verify/icon_rounded.png'

    for size in [16, 32, 64, 128, 256, 512]:
        print(f"生成 {size}x{size} 图标...")
        create_icon(size)

    print("生成 1024x1024 主图标...")
    img_1024 = create_icon(1024)
    img_1024.save(png_path)
    img_1024.save(output_icns)
    print(f"图标生成成功: {output_icns}")
    print(f"已保存 PNG 图标: {png_path}")

if __name__ == '__main__':
    main()
