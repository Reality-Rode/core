#if UNITY_EDITOR
using System;
using UnityEngine;

public static class StudioDashInputRegression
{
    public static void Run()
    {
        var simulation = new DashSimulation(60);
        simulation.Step(Vector2.zero, true, false);
        Require(simulation.DashStarted, "The initial hold should start a dash.");
        for (int tick = 0; tick < 61; tick++)
        {
            simulation.Step(Vector2.zero, true, false);
            Require(!simulation.DashStarted, "Holding Space must not start another dash.");
        }
        Require(simulation.Ready, "The original hold should outlast the cooldown.");

        // Two input updates occur before there is enough time for another fixed tick.
        simulation.LatchDashPress(false);
        simulation.LatchDashPress(true);
        simulation.Step(Vector2.zero, true, false);
        Require(simulation.DashStarted, "A release and repress between ticks should start a dash.");

        for (int tick = 0; tick < 61; tick++)
        {
            simulation.Step(Vector2.zero, true, false);
            Require(!simulation.DashStarted, "The latched press should be consumed once.");
        }

        simulation.LatchDashPress(true);
        simulation.Step(Vector2.zero, true, true);
        Require(!simulation.DashStarted, "A press consumed during a paused tick should not start a dash.");
        simulation.Step(Vector2.zero, true, false);
        Require(!simulation.DashStarted, "Resuming with Space still held should not start a dash.");

        simulation.LatchDashPress(true);
        simulation.Step(Vector2.zero, false, false);
        Require(simulation.DashStarted, "A tap that ends before the tick should start a dash.");
    }

    private static void Require(bool condition, string message)
    {
        if (!condition)
            throw new InvalidOperationException(message);
    }
}
#endif
