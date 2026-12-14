using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
using NAudio.CoreAudioApi;
using NAudio.Wave;

internal static class RecorderHost
{
    private static readonly WaveFormat Format = WaveFormat.CreateIeeeFloatWaveFormat(48000, 2);

    [MTAThread]
    private static int Main(string[] args)
    {
        Console.OutputEncoding = new UTF8Encoding(false);
        try
        {
            using (var devices = new MMDeviceEnumerator())
            {
                if (args.Length == 1 && args[0] == "devices")
                {
                    ListDevices(devices, DataFlow.Render, "output");
                    ListDevices(devices, DataFlow.Capture, "input");
                }
                else if (args.Length == 3 && args[0] == "audio")
                {
                    using (var output = Open(devices, args[1], DataFlow.Render))
                    using (var input = Open(devices, args[2], DataFlow.Capture))
                        Capture(output, input);
                }
                else throw new ArgumentException("音频参数无效");
            }
            return 0;
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine(ex.Message);
            return 1;
        }
    }

    private static void ListDevices(MMDeviceEnumerator devices, DataFlow flow, string kind)
    {
        string defaultId = "";
        if (devices.HasDefaultAudioEndpoint(flow, Role.Multimedia))
            using (var endpoint = devices.GetDefaultAudioEndpoint(flow, Role.Multimedia))
                defaultId = endpoint.ID;
        foreach (var device in devices.EnumerateAudioEndPoints(flow, DeviceState.Active).OrderByDescending(x => x.ID == defaultId))
            using (device)
                Console.WriteLine("{0}\t{1}\t{2}", kind, device.ID,
                    device.FriendlyName.Replace('\t', ' ').Replace('\r', ' ').Replace('\n', ' '));
    }

    private static WasapiCapture Open(MMDeviceEnumerator devices, string id, DataFlow flow)
    {
        if (String.IsNullOrEmpty(id)) return null;
        using (var device = devices.GetDevice(id))
        {
            if (device.DataFlow != flow || device.State != DeviceState.Active)
                throw new InvalidOperationException("所选音频设备不可用");
            WasapiCapture capture = flow == DataFlow.Render
                ? new WasapiLoopbackCapture(device) : new WasapiCapture(device, false, 40);
            capture.WaveFormat = Format;
            return capture;
        }
    }

    private static void Capture(WasapiCapture output, WasapiCapture input)
    {
        var sources = new[] { output, input }.Where(x => x != null).ToList();
        if (sources.Count == 0) throw new ArgumentException("未指定音源");
        var buffers = new List<BufferedWaveProvider>();
        using (var stopped = new ManualResetEvent(false))
        {
            Exception error = null;
            foreach (var source in sources)
            {
                var buffer = new BufferedWaveProvider(Format)
                {
                    BufferDuration = TimeSpan.FromMilliseconds(300), DiscardOnBufferOverflow = true
                };
                buffers.Add(buffer);
                source.DataAvailable += (sender, e) => buffer.AddSamples(e.Buffer, 0, e.BytesRecorded);
                source.RecordingStopped += (sender, e) =>
                {
                    error = e.Exception ?? new IOException("录制音源已停止");
                    stopped.Set();
                };
                source.StartRecording();
            }
            const int frames = 960;
            var packet = new byte[frames * 2 * sizeof(float)];
            var samples = new float[frames * 2];
            var clock = Stopwatch.StartNew();
            long next = 60;
            var stream = Console.OpenStandardOutput();
            while (!stopped.WaitOne((int)Math.Max(0, next - clock.ElapsedMilliseconds)))
            {
                next += 20;
                Array.Clear(samples, 0, samples.Length);
                foreach (var buffer in buffers)
                {
                    buffer.Read(packet, 0, packet.Length);
                    for (int i = 0; i < samples.Length; i++)
                        samples[i] += BitConverter.ToSingle(packet, i * sizeof(float)) / buffers.Count;
                }
                Buffer.BlockCopy(samples, 0, packet, 0, packet.Length);
                stream.Write(packet, 0, packet.Length);
                stream.Flush();
            }
            if (error != null) throw error;
        }
    }
}
