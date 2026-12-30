using UnityEngine;

public sealed class StudioDashRoom : MonoBehaviour
{
    private const int LiveFps = 60;
    private const float TickLength = 1f / LiveFps;
    private const float CanvasWidth = 1100f;
    private const float CanvasHeight = 700f;
    private const float PixelsPerUnit = 96f;
    private static readonly Rect Arena = new Rect(94f, 137f, 912f, 489.6f);
    private static readonly Color Background = new Color32(11, 16, 22, 255);
    private static readonly Color Floor = new Color32(20, 31, 40, 255);
    private static readonly Color Grid = new Color32(30, 45, 55, 255);
    private static readonly Color Edge = new Color32(60, 83, 93, 255);
    private static readonly Color Ink = new Color32(237, 244, 239, 255);
    private static readonly Color Muted = new Color32(171, 193, 192, 255);
    private static readonly Color Mint = new Color32(154, 245, 179, 255);
    private static readonly Color Amber = new Color32(250, 193, 107, 255);

    private readonly DashReadinessCue cue = new DashReadinessCue();
    private DashSimulation simulation;
    private bool rehearsing;
    private bool invertCue;
    internal bool VisibleCue => invertCue ? !cue.Visible : cue.Visible;
    private bool paused;
    private bool won;
    private float accumulator;
    private GUIStyle label;

    private void Start()
    {
        if (StudioDashReplay.RunIfRequested())
        {
            enabled = false;
            return;
        }

        var roomCamera = new GameObject("Room Camera").AddComponent<Camera>();
        roomCamera.clearFlags = CameraClearFlags.SolidColor;
        roomCamera.backgroundColor = Background;
        roomCamera.cullingMask = 0;
        ResetRoom();
        rehearsing = StudioDashReplay.StartRehearsal(this);
    }

    internal void ShowFrame(DashSimulation state, bool frozen, bool broken)
    {
        simulation = state;
        cue.Present(state);
        paused = frozen;
        won = state.ReachedGoal;
        invertCue = broken;
    }

    private void ResetRoom()
    {
        simulation = new DashSimulation(LiveFps, -1.5f);
        cue.Present(simulation);
        paused = false;
        won = false;
        accumulator = 0f;
    }

    private void Update()
    {
        if (rehearsing || simulation == null)
            return;

        if (Input.GetKeyDown(KeyCode.R))
            ResetRoom();
        if (Input.GetKeyDown(KeyCode.Escape) || Input.GetKeyDown(KeyCode.P))
            paused = !paused;

        bool dashHeld = Input.GetKey(KeyCode.Space);
        simulation.LatchDashPress(Input.GetKeyDown(KeyCode.Space));
        var movement = new Vector2(
            Direction(KeyCode.D, KeyCode.RightArrow) - Direction(KeyCode.A, KeyCode.LeftArrow),
            Direction(KeyCode.W, KeyCode.UpArrow) - Direction(KeyCode.S, KeyCode.DownArrow));
        movement = Vector2.ClampMagnitude(movement, 1f);

        accumulator += Mathf.Min(Time.unscaledDeltaTime, 0.1f);
        while (accumulator >= TickLength)
        {
            simulation.Step(movement, dashHeld, paused || won);
            cue.Present(simulation);
            won |= simulation.ReachedGoal;
            accumulator -= TickLength;
        }
    }

    private static int Direction(KeyCode primary, KeyCode alternate)
    {
        return Input.GetKey(primary) || Input.GetKey(alternate) ? 1 : 0;
    }

    private void OnGUI()
    {
        if (simulation == null || Event.current.type != EventType.Repaint)
            return;

        if (label == null)
            label = new GUIStyle(GUI.skin.label);

        float scale = Mathf.Min(Screen.width / CanvasWidth, Screen.height / CanvasHeight);
        Matrix4x4 originalMatrix = GUI.matrix;
        Color originalColor = GUI.color;
        GUI.matrix = Matrix4x4.TRS(
            new Vector3((Screen.width - CanvasWidth * scale) / 2f,
                (Screen.height - CanvasHeight * scale) / 2f, 0f),
            Quaternion.identity,
            new Vector3(scale, scale, 1f));

        Fill(new Rect(0f, 0f, CanvasWidth, CanvasHeight), Background);
        TitleAndControls();
        DrawArena();
        if (paused || won)
            DrawOverlay();

        GUI.matrix = originalMatrix;
        GUI.color = originalColor;
    }

    private void TitleAndControls()
    {
        Caption(new Rect(94f, 34f, 550f, 52f), "THRESHOLD DASH", 39, Ink, true);
        Caption(new Rect(96f, 88f, 660f, 28f),
            "Find the opening in the barrier and reach the green marker.", 18, Muted);

        Color cueColor = VisibleCue ? Mint : Amber;
        var cueBox = new Rect(805f, 49f, 201f, 51f);
        Fill(cueBox, Floor);
        Outline(cueBox, Edge, 1f);
        if (VisibleCue)
            Fill(new Rect(822f, 67f, 15f, 15f), cueColor);
        else
            Outline(new Rect(822f, 67f, 15f, 15f), cueColor, 2f);
        Caption(new Rect(849f, 60f, 153f, 30f),
            VisibleCue ? "DASH READY" : "RECHARGING", 18, cueColor, true);

        Caption(new Rect(94f, 645f, 912f, 31f),
            "WASD / ARROWS  Move      SPACE  Dash      ESC / P  Pause      R  Restart", 18, Ink);
    }

    private void DrawArena()
    {
        Fill(Arena, Floor);
        for (float x = -2f; x < DashSimulation.RoomRight; x += 0.5f)
        {
            Vector2 line = ToCanvas(new Vector2(x, 0f));
            Fill(new Rect(line.x, Arena.y, 1f, Arena.height), Grid);
        }
        for (float y = -2.5f; y < DashSimulation.RoomHalfHeight; y += 0.5f)
        {
            Vector2 line = ToCanvas(new Vector2(0f, y));
            Fill(new Rect(Arena.x, line.y, Arena.width, 1f), Grid);
        }
        Outline(Arena, Edge, 2f);

        Vector2 goal = ToCanvas(DashSimulation.Goal);
        for (int size = 90; size >= 38; size -= 26)
            Outline(Square(goal, size), size == 38 ? Mint : Edge, 2f);
        Fill(Square(goal, 9f), Mint);

        Vector2 wall = ToCanvas(new Vector2(DashSimulation.WallLeft, 0f));
        float wallWidth = (DashSimulation.WallRight - DashSimulation.WallLeft) * PixelsPerUnit;
        float gap = DashSimulation.GapHalfHeight * PixelsPerUnit;
        DrawWall(new Rect(wall.x, Arena.y, wallWidth, wall.y - gap - Arena.y));
        DrawWall(new Rect(wall.x, wall.y + gap, wallWidth, Arena.yMax - wall.y - gap));
        Fill(new Rect(wall.x - 7f, wall.y - gap - 3f, wallWidth + 14f, 4f), Mint);
        Fill(new Rect(wall.x - 7f, wall.y + gap - 1f, wallWidth + 14f, 4f), Mint);

        Vector2 player = ToCanvas(simulation.Position);
        float diameter = 2f * DashSimulation.PlayerRadius * PixelsPerUnit;
        Fill(Square(player + new Vector2(4f, 5f), diameter), Background);
        Fill(Square(player, diameter), Ink);
        Outline(Square(player, diameter - 10f), Floor, 2f);
        Fill(Square(player, 12f), VisibleCue ? Mint : Amber);
    }

    private static void DrawWall(Rect wall)
    {
        Fill(wall, Edge);
        Fill(new Rect(wall.x + 4f, wall.y, wall.width - 8f, wall.height), Grid);
        for (float y = wall.y + 13f; y + 4f < wall.yMax; y += 20f)
            Fill(new Rect(wall.x + 10f, y, wall.width - 20f, 4f), Edge);
    }

    private void DrawOverlay()
    {
        Fill(Arena, new Color(Background.r, Background.g, Background.b, 0.74f));
        var panel = new Rect(351f, 313f, 398f, 125f);
        Fill(panel, Background);
        Outline(panel, won ? Mint : Edge, 2f);
        Caption(new Rect(373f, 328f, 352f, 57f),
            won ? "THROUGH THE GATE" : "PAUSED", 31, Ink, true);
        Caption(new Rect(373f, 385f, 352f, 32f),
            won ? "Press R to run the room again." : "Press Esc or P to resume.", 18, Muted);
    }

    private static Vector2 ToCanvas(Vector2 world)
    {
        return new Vector2(
            Arena.x + (world.x - DashSimulation.RoomLeft) * PixelsPerUnit,
            Arena.y + (DashSimulation.RoomHalfHeight - world.y) * PixelsPerUnit);
    }

    private static Rect Square(Vector2 point, float side)
    {
        return new Rect(point.x - side / 2f, point.y - side / 2f, side, side);
    }

    private void Caption(Rect bounds, string text, int size, Color color, bool bold = false)
    {
        GUI.color = Color.white;
        label.fontSize = size;
        label.fontStyle = bold ? FontStyle.Bold : FontStyle.Normal;
        label.normal.textColor = color;
        GUI.Label(bounds, text, label);
    }

    private static void Outline(Rect bounds, Color color, float stroke)
    {
        Fill(new Rect(bounds.x, bounds.y, bounds.width, stroke), color);
        Fill(new Rect(bounds.x, bounds.yMax - stroke, bounds.width, stroke), color);
        Fill(new Rect(bounds.x, bounds.y, stroke, bounds.height), color);
        Fill(new Rect(bounds.xMax - stroke, bounds.y, stroke, bounds.height), color);
    }

    private static void Fill(Rect bounds, Color color)
    {
        GUI.color = color;
        GUI.DrawTexture(bounds, Texture2D.whiteTexture);
    }
}
