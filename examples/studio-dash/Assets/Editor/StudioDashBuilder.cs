using System;
using System.IO;
using UnityEditor;
using UnityEditor.Build;
using UnityEditor.Build.Reporting;
using UnityEngine;

public static class StudioDashBuilder
{
    private const string RoomScene = "Assets/DashRoom.unity";

    public static void Build()
    {
        const string editorVersion = "6000.4.11f1";
        if (Application.unityVersion != editorVersion)
            throw new InvalidOperationException($"Use Unity {editorVersion}. Found {Application.unityVersion}.");

        string[] args = Environment.GetCommandLineArgs();
        int argument = Array.IndexOf(args, "-rrBuildPath");
        if (argument < 0 || argument + 1 >= args.Length || !Path.IsPathRooted(args[argument + 1]))
            throw new ArgumentException("-rrBuildPath requires an absolute executable path.");

        string executable = args[argument + 1];
        Directory.CreateDirectory(Path.GetDirectoryName(executable));

        PlayerSettings.productName = "Threshold Dash";
        PlayerSettings.companyName = "RealityRode";
        PlayerSettings.defaultScreenWidth = 1100;
        PlayerSettings.defaultScreenHeight = 700;
        PlayerSettings.fullScreenMode = FullScreenMode.Windowed;
        PlayerSettings.SetScriptingBackend(NamedBuildTarget.Standalone, ScriptingImplementation.Mono2x);
        EditorUserBuildSettings.standaloneBuildSubtarget = StandaloneBuildSubtarget.Player;

        BuildReport build = BuildPipeline.BuildPlayer(
            new[] { RoomScene }, executable, BuildTarget.StandaloneWindows64, BuildOptions.None);
        if (build.summary.result != BuildResult.Succeeded)
            throw new InvalidOperationException($"Win64 build ended with {build.summary.result}.");
    }
}
