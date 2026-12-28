using System;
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

    private static void WriteReport(string outputPath)
    {
        TextAsset trialAsset = Resources.Load<TextAsset>("Trial");
        if (trialAsset == null)
            throw new InvalidDataException("The build is missing its baked trial identity.");

        TrialIdentity identity = JsonUtility.FromJson<TrialIdentity>(trialAsset.text);
        if (identity == null ||
            !Regex.IsMatch(identity.run_id ?? "", @"\A[0-9a-f]{32}\z") ||
            !Regex.IsMatch(identity.revision ?? "", @"\A[0-9a-f]{40}\z"))
            throw new InvalidDataException("The baked trial identity is invalid.");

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
        int readyFrame = 3 * fps / 2;
        var frames = new Frame[2 * fps];
        for (int frame = 0; frame < frames.Length; frame++)
        {
            bool held = frame != fps / 3 && frame != readyFrame + 2;
            bool paused = frame >= fps / 2 && frame < fps;
            simulation.Step(Vector2.zero, held, paused);
            cue.Present(simulation);
            frames[frame] = new Frame
            {
                frame = frame,
                held = held,
                paused = paused,
                started = simulation.DashStarted,
                x = simulation.Position.x,
                ready = simulation.Ready,
                cue = cue.Visible
            };
        }

        return new Trial { fps = fps, lane = lane, frames = frames };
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
