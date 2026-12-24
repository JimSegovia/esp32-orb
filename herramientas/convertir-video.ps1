# Convierte un video al formato de la pantalla (240x240, 25 fps, MJPEG, sin audio).
# Uso: .\convertir-video.ps1 mi-video.mp4 [salida.mjpeg]
param(
  [Parameter(Mandatory)][string]$Entrada,
  [string]$Salida = [IO.Path]::ChangeExtension($Entrada, '.mjpeg'),
  [int]$Calidad = 6   # 2 = mejor y mas pesado, 15 = peor y mas ligero
)
$filtro = 'fps=25,scale=240:240:force_original_aspect_ratio=increase:flags=lanczos,crop=240:240'
ffmpeg -hide_banner -loglevel warning -i $Entrada -an -vf $filtro -pix_fmt yuvj420p -c:v mjpeg -huffman default -q:v $Calidad -f mjpeg $Salida
if ($LASTEXITCODE -ne 0) { throw 'ffmpeg no pudo convertir el video' }
'{0}: {1:N1} MB' -f $Salida, ((Get-Item $Salida).Length / 1MB)
