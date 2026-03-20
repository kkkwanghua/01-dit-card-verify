#!/usr/bin/env python3
"""创建苹果风格圆角图标"""
from PIL import Image, ImageDraw, ImageFont
import os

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
    
    # 渐变背景色 - 使用蓝色渐变
    # 绘制圆角矩形背景
    for y in range(size):
        # 从上到下的渐变
        ratio = y / size
        r = int(30 + ratio * 20)  # 深蓝到浅蓝
        g = int(100 + ratio * 50)
        b = int(200 + ratio * 30)
        
        for x in range(size):
            # 检查是否在圆角矩形内
            in_rect = True
            
            # 四个角的检测
            corners = [
                (radius, radius),  # 左上
                (size - radius, radius),  # 右上
                (radius, size - radius),  # 左下
                (size - radius, size - radius)  # 右下
            ]
            
            in_corner = False
            for cx, cy in corners:
                dx = abs(x - cx)
                dy = abs(y - cy)
                corner_type = ""
                if x < radius and y < radius:  # 左上
                    corner_type = "tl"
                elif x >= size - radius and y < radius:  # 右上
                    corner_type = "tr"
                elif x < radius and y >= size - radius:  # 左下
                    corner_type = "bl"
                elif x >= size - radius and y >= size - radius:  # 右下
                    corner_type = "br"
                else:
                    corner_type = None
                
                if corner_type:
                    if corner_type == "tl":
                        dist = ((x - radius) ** 2 + (y - radius) ** 2) ** 0.5
                    elif corner_type == "tr":
                        dist = ((x - (size - radius)) ** 2 + (y - radius) ** 2) ** 0.5
                    elif corner_type == "bl":
                        dist = ((x - radius) ** 2 + (y - (size - radius)) ** 2) ** 0.5
                    elif corner_type == "br":
                        dist = ((x - (size - radius)) ** 2 + (y - (size - radius)) ** 2) ** 0.5
                    
                    if dist > radius:
                        in_rect = False
                        break
            
            if in_rect:
                # 添加轻微阴影效果
                shadow_offset = int(size * 0.02)
                if y > shadow_offset and x > shadow_offset:
                    shadow_alpha = max(0, 80 - (y - shadow_offset) * 2)
                else:
                    shadow_alpha = 0
                
                alpha = 255
                img.putpixel((x, y), (r, g, b, alpha))
    
    # 创建圆角矩形遮罩
    mask = create_rounded_rect_mask((size, size), radius)
    
    # 应用遮罩
    result = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    result.paste(img, mask=mask)
    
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
    import tempfile
    import shutil
    import subprocess
    
    # 创建临时目录
    iconset_dir = tempfile.mkdtemp(prefix='iconset_')
    iconset_path = os.path.join(iconset_dir, 'AppIcon.iconset')
    os.makedirs(iconset_path, exist_ok=True)
    
    # macOS 图标所需尺寸
    sizes = [16, 32, 64, 128, 256, 512, 1024]
    
    for size in sizes:
        print(f"生成 {size}x{size} 图标...")
        img = create_icon(size)
        
        # 标准尺寸
        img.save(os.path.join(iconset_path, f'icon_{size}x{size}.png'))
        
        # @2x 版本
        if size <= 512:
            img.save(os.path.join(iconset_path, f'icon_{size//2}x{size//2}@2x.png'))
    
    # 使用 iconutil 生成 icns
    output_icns = '/Users/admin/Documents/MRH/CodeBuddyCN/01-dit_card_verify/icon_rounded.icns'
    
    print("生成 icns 文件...")
    result = subprocess.run(
        ['iconutil', '-c', 'icns', '-o', output_icns, iconset_path],
        capture_output=True,
        text=True
    )
    
    # 清理临时目录
    shutil.rmtree(iconset_dir)
    
    if result.returncode == 0:
        print(f"图标生成成功: {output_icns}")
    else:
        print(f"生成失败: {result.stderr}")
        # 备用方案：保存 512x512 PNG
        img_512 = create_icon(512)
        png_path = '/Users/admin/Documents/MRH/CodeBuddyCN/01-dit_card_verify/icon_rounded.png'
        img_512.save(png_path)
        print(f"已保存 PNG 图标: {png_path}")

if __name__ == '__main__':
    main()
