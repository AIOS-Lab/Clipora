import json
import math
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtCore import QBuffer, QIODevice, Qt
from PyQt6.QtGui import QImage


@dataclass(frozen=True)
class TextLine:
    text: str
    left: int
    top: int
    right: int
    bottom: int


@dataclass(frozen=True)
class Recognition:
    lines: tuple[TextLine, ...]

    @property
    def text(self):
        return '\n'.join(line.text for line in self.lines)


_WINDOWS_OCR = r'''
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
function Wait-OcrOperation($operation, [type]$resultType) {
    $task = $asTask.MakeGenericMethod($resultType).Invoke($null, @($operation))
    $task.GetAwaiter().GetResult()
}
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (!$engine) { throw 'No OCR language available' }
$bytes = [System.IO.MemoryStream]::new()
[Console]::OpenStandardInput().CopyTo($bytes)
$bytes.Position = 0
$stream = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($bytes)
$decoder = Wait-OcrOperation ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Wait-OcrOperation ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$result = Wait-OcrOperation ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$lines = @(foreach ($line in $result.Lines) {
    if (!$line.Words.Count) { continue }
    $l = $bitmap.PixelWidth; $t = $bitmap.PixelHeight; $r = 0; $b = 0
    foreach ($word in $line.Words) {
        $box = $word.BoundingRect
        $l = [Math]::Min([double]$l, $box.X); $t = [Math]::Min([double]$t, $box.Y)
        $r = [Math]::Max([double]$r, ($box.X + $box.Width)); $b = [Math]::Max([double]$b, ($box.Y + $box.Height))
    }
    [PSCustomObject]@{ text = $line.Text; l = $l; t = $t; r = $r; b = $b }
})
ConvertTo-Json -InputObject $lines -Compress
'''


def recognize(image: QImage) -> Recognition:
    if image.isNull():
        raise ValueError('选区为空')
    if os.name != 'nt':
        raise RuntimeError('本地识别需要 Windows 文字识别组件')
    frame = image
    if max(image.width(), image.height()) > 4000:
        frame = image.scaled(4000, 4000, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not frame.save(buffer, 'PNG'):
        raise RuntimeError('无法编码选区')
    shell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    try:
        result = subprocess.run([str(shell), '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', _WINDOWS_OCR],
                                input=bytes(buffer.data()), capture_output=True, timeout=25,
                                creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError('本地文字识别超时') from exc
    if result.returncode:
        raise RuntimeError('Windows 文字识别失败，请检查系统的语言识别组件。' + result.stderr.decode('utf-8', 'replace')[:180])
    sx, sy = image.width() / frame.width(), image.height() / frame.height()
    return Recognition(tuple(TextLine(row['text'], math.floor(row['l'] * sx), math.floor(row['t'] * sy),
                                      math.ceil(row['r'] * sx), math.ceil(row['b'] * sy))
                             for row in json.loads(result.stdout)))
