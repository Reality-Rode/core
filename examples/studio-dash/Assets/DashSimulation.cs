using UnityEngine;

internal sealed class DashSimulation
{
    internal const float PlayerRadius = 0.25f;
    internal const float WallLeft = 2f;
    internal const float WallRight = 2.45f;
    internal const float GapHalfHeight = 0.7f;
    internal const float RoomLeft = -2.5f;
    internal const float RoomRight = 7f;
    internal const float RoomHalfHeight = 2.55f;
    internal static readonly Vector2 Goal = new Vector2(6f, 0f);

    private readonly int framesPerSecond;
    private int gameTick;
    private int nextDashTick;
    private int dashTicksLeft;
    private bool previousHeld;
    private bool pendingDashPress;
    private Vector2 facing = Vector2.right;
    private Vector2 dashDirection;

    internal Vector2 Position { get; private set; }
    internal bool DashStarted { get; private set; }
    internal bool Ready { get; private set; } = true;
    internal bool ReachedGoal => (Position - Goal).sqrMagnitude <= 0.36f;

    internal DashSimulation(int framesPerSecond, float startingY = 0f)
    {
        this.framesPerSecond = framesPerSecond;
        Position = new Vector2(0f, startingY);
    }

    internal void LatchDashPress(bool pressed)
    {
        pendingDashPress |= pressed;
    }

    internal void Step(Vector2 movement, bool held, bool paused)
    {
        bool pressed = pendingDashPress || (held && !previousHeld);
        pendingDashPress = false;
        previousHeld = held;
        DashStarted = false;
        if (paused)
            return;

        if (movement.sqrMagnitude > 0f)
            facing = movement.normalized;

        if (pressed && gameTick >= nextDashTick)
        {
            DashStarted = true;
            nextDashTick = gameTick + framesPerSecond;
            dashTicksLeft = framesPerSecond / 5;
            dashDirection = facing;
        }

        Ready = gameTick >= nextDashTick;
        if (dashTicksLeft > 0)
        {
            Move(dashDirection * (15f / framesPerSecond));
            dashTicksLeft--;
        }
        else
        {
            Move(movement * (3.25f / framesPerSecond));
        }

        // This frame samples the current tick. The next frame sees the elapsed tick.
        gameTick++;
    }

    private void Move(Vector2 delta)
    {
        Vector2 old = Position;
        float leftLimit = WallLeft - PlayerRadius;
        float rightLimit = WallRight + PlayerRadius;
        float gapLimit = GapHalfHeight - PlayerRadius;

        float x = Mathf.Clamp(old.x + delta.x, RoomLeft + PlayerRadius, RoomRight - PlayerRadius);
        if (Mathf.Abs(old.y) > gapLimit)
        {
            if (old.x <= leftLimit)
                x = Mathf.Min(x, leftLimit);
            else if (old.x >= rightLimit)
                x = Mathf.Max(x, rightLimit);
        }

        float y = Mathf.Clamp(
            old.y + delta.y,
            -RoomHalfHeight + PlayerRadius,
            RoomHalfHeight - PlayerRadius);
        if (x > leftLimit && x < rightLimit)
            y = Mathf.Clamp(y, -gapLimit, gapLimit);

        Position = new Vector2(x, y);
    }
}

internal sealed class DashReadinessCue
{
    internal bool Visible { get; private set; }

    internal void Present(DashSimulation simulation)
    {
        Visible = simulation.Ready;
    }
}
