using System;
using System.Collections;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using UnityEngine;

internal static class StudioDashReplay
{
    internal static bool RunIfRequested()
    {
        string[] args = Environment.GetCommandLineArgs();
        int argument = Array.IndexOf(args, "-rrReport");
        if (argument < 0)
            return false;

        try
        {
            if (argument + 1 >= args.Length || !Path.IsPathRooted(args[argument + 1]))
                throw new ArgumentException("-rrReport requires an absolute file path.");

            WriteReport(args[argument + 1]);
            Application.Quit(0);
        }
        catch (Exception exception)
        {
            Debug.LogException(exception);
            Application.Quit(1);
        }

        return true;
    }

    private static TrialIdentity ReadIdentity()
    {
        TextAsset trialAsset = Resources.Load<TextAsset>("Trial");
        if (trialAsset == null)
            throw new InvalidDataException("The build is missing its baked trial identity.");

        TrialIdentity identity = JsonUtility.FromJson<TrialIdentity>(trialAsset.text);
        if (identity == null ||
            !Regex.IsMatch(identity.run_id ?? "", @"\A[0-9a-f]{32}\z") ||
            !Regex.IsMatch(identity.revision ?? "", @"\A[0-9a-f]{40}\z"))
            throw new InvalidDataException("The baked trial identity is invalid.");

        return identity;
    }

    private static void WriteReport(string outputPath)
    {
        var identity = ReadIdentity();
        var report = new Report
        {
            schema = 1,
            run_id = identity.run_id,
            revision = identity.revision,
            trials = new[]
            {
                RunTrial(30, "gap", 0f),
                RunTrial(30, "wall", -1.5f),
                RunTrial(60, "gap", 0f),
                RunTrial(60, "wall", -1.5f)
            }
        };

        Save(outputPath, report);
    }

    private static void Save(string outputPath, object report)
    {
        string temporaryPath = outputPath + ".tmp";
        using (var output = new FileStream(temporaryPath, FileMode.CreateNew, FileAccess.Write))
        using (var writer = new StreamWriter(output, new UTF8Encoding(false)))
            writer.Write(JsonUtility.ToJson(report));
        File.Move(temporaryPath, outputPath);
    }

    private static Trial RunTrial(int fps, string lane, float startingY)
    {
        var simulation = new DashSimulation(fps, startingY);
        var cue = new DashReadinessCue();
        var frames = new Frame[2 * fps];
        for (int frame = 0; frame < frames.Length; frame++)
        {
            frames[frame] = Step(simulation, fps, frame);
            cue.Present(simulation);
            frames[frame].cue = cue.Visible;
        }
        return new Trial { fps = fps, lane = lane, frames = frames };
    }

    private static Frame Step(DashSimulation simulation, int fps, int frame)
    {
        bool held = frame != fps / 3 && frame != 3 * fps / 2 + 2;
        bool paused = frame >= fps / 2 && frame < fps;
        simulation.Step(Vector2.zero, held, paused);
        return new Frame
        {
            frame = frame,
            held = held,
            paused = paused,
            started = simulation.DashStarted,
            x = simulation.Position.x,
            ready = simulation.Ready
        };
    }

    internal static bool StartRehearsal(StudioDashRoom room)
    {
        string[] args = Environment.GetCommandLineArgs();
        int argument = Array.IndexOf(args, "-rrRehearse");
        if (argument < 0)
            return false;

        if (argument + 1 >= args.Length || !Path.IsPathRooted(args[argument + 1]))
        {
            Application.Quit(1);
            return true;
        }
        Application.runInBackground = true;
        QualitySettings.vSyncCount = 0;
        room.StartCoroutine(Supervise(Rehearse(room, args[argument + 1],
            Array.IndexOf(args, "-rrInvertCue") >= 0)));
        return true;
    }

    private static IEnumerator Supervise(IEnumerator replay)
    {
        while (true)
        {
            try
            {
                if (!replay.MoveNext())
                    break;
            }
            catch (Exception exception)
            {
                Debug.LogException(exception);
                Application.Quit(1);
                yield break;
            }
            yield return replay.Current;
        }
        Application.Quit(0);
    }

    private static IEnumerator Rehearse(StudioDashRoom room, string path, bool broken)
    {
        var identity = ReadIdentity();
        var report = new Rehearsal
        {
            run_id = identity.run_id,
            revision = identity.revision,
            inverted = broken,
            cpu = SystemInfo.processorType,
            gpu = SystemInfo.graphicsDeviceName,
            api = SystemInfo.graphicsDeviceType.ToString(),
            os = SystemInfo.operatingSystem,
            quality = QualitySettings.names[QualitySettings.GetQualityLevel()],
            width = Screen.width,
            height = Screen.height,
            trials = new Trial[4],
            timing = new Intervals[4]
        };
        var end = new WaitForEndOfFrame();
        int index = 0;
        foreach (int fps in new[] { 30, 60 })
        foreach (string lane in new[] { "gap", "wall" })
        {
            Application.targetFrameRate = fps;
            for (int i = 0; i < 10; i++)
                yield return end;

            var simulation = new DashSimulation(fps, lane == "gap" ? 0f : -1.5f);
            var frames = new Frame[2 * fps];
            var intervals = new double[frames.Length];
            double previous = Time.realtimeSinceStartupAsDouble;
            for (int i = 0; i < frames.Length; i++)
            {
                frames[i] = Step(simulation, fps, i);
                room.ShowFrame(simulation, frames[i].paused, broken);
                frames[i].cue = room.VisibleCue;
                yield return end;
                double now = Time.realtimeSinceStartupAsDouble;
                intervals[i] = (now - previous) * 1000;
                previous = now;
            }
            report.trials[index] = new Trial { fps = fps, lane = lane, frames = frames };
            report.timing[index++] = new Intervals { fps = fps, lane = lane, ms = intervals };
        }

        // Read back two known states outside the timed windows.
        var sample = new DashSimulation(60);
        var texture = new Texture2D(Screen.width, Screen.height, TextureFormat.RGB24, false);
        for (int i = 0; i <= 90; i++)
        {
            Step(sample, 60, i);
            if (i != 2 && i != 90)
                continue;
            room.ShowFrame(sample, false, broken);
            yield return end;
            texture.ReadPixels(new Rect(0, 0, Screen.width, Screen.height), 0, 0, false);
            byte[] rgb = texture.GetRawTextureData();
            using (var file = new FileStream(path + "." + i, FileMode.CreateNew, FileAccess.Write))
                file.Write(rgb, 0, rgb.Length);
        }
        UnityEngine.Object.Destroy(texture);
        Save(path, report);
    }

    [Serializable]
    private sealed class Rehearsal
    {
        public string run_id, revision, cpu, gpu, api, os, quality;
        public bool inverted;
        public int width, height;
        public Trial[] trials;
        public Intervals[] timing;
    }

    [Serializable]
    private sealed class Intervals
    {
        public int fps;
        public string lane;
        public double[] ms;
    }

    [Serializable]
    private sealed class TrialIdentity
    {
        public string run_id = "";
        public string revision = "";
    }

    [Serializable]
    private sealed class Report
    {
        public int schema;
        public string run_id;
        public string revision;
        public Trial[] trials;
    }

    [Serializable]
    private sealed class Trial
    {
        public int fps;
        public string lane;
        public Frame[] frames;
    }

    [Serializable]
    private struct Frame
    {
        public int frame;
        public bool held;
        public bool paused;
        public bool started;
        public float x;
        public bool ready;
        public bool cue;
    }
}
