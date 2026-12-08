using System;
using System.Collections;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.SceneManagement;
using UnityEngine.UI;

// Captures research telemetry during play and reports it to the research
// logging backend (Cloudflare Worker -> D1): clicks, AI-generated text,
// user-written responses, card deals/refreshes, and time spent per screen.
// Bootstraps itself on startup so it doesn't need to be placed in any scene.
// Runs before the EventSystem (-1000), so a click whose press and release
// land in one frame is named before its button changes the screen (the
// dictionary's book hides itself on open, and was logged as "Canvas").
[DefaultExecutionOrder(-1001)]
public class ClickLogger : MonoBehaviour
{
    private const string WorkerUrl = "https://psych-log.superscaryskeleton.workers.dev";

    // What to call each scene in the data. Every scene's time-on-screen is
    // reported; a scene missing from this map is logged under its raw scene
    // name rather than dropped. Keep the worker's SCREEN_LABELS (reports.js)
    // in sync when adding entries.
    private static readonly Dictionary<string, string> SceneToMenuName = new Dictionary<string, string>
    {
        { "SplashScene", "main_menu" },
        { "IntroductionScene", "introduction" },
        { "RulesScene", "rules" },
        { "SaveSelectScene", "save_select" },
        { "LoadingScene", "loading" },
        { "GameScene", "respond" },
        { "GradingScene", "grading" },
        { "ReviewScene", "review" },
        { "GameEndScene", "game_end" },
        { "CreditsScene", "credits" }, // not a scene: CreditsScreen lays it over the menu
    };

    private static ClickLogger _instance;
    private string _sessionId;
    private string _username;

    // Every logged event has a foreign key on sessions, so nothing is sent
    // before /session/start finishes (it would be silently dropped by the FK
    // constraint) -- events just keep piling up in the pending lists below
    // until the session is ready and the next flush point arrives.
    private bool _sessionReady;

    // All logging events are cached here rather than sent as they happen,
    // and are flushed to the backend once per menu load (see FlushBatch),
    // to keep network chatter to one request per screen instead of one per
    // click/response/card event -- and every 30 seconds as a backstop
    // (FlushPeriodically), so a long screen or a killed tab loses little.
    private readonly List<ClickLogPayload> _pendingClicks = new List<ClickLogPayload>();
    private readonly List<AiResponsePayload> _pendingAiResponses = new List<AiResponsePayload>();
    private readonly List<UserResponsePayload> _pendingUserResponses = new List<UserResponsePayload>();
    private readonly List<CardEventPayload> _pendingCardEvents = new List<CardEventPayload>();
    private readonly List<MenuDurationPayload> _pendingMenuDurations = new List<MenuDurationPayload>();

    private string _currentMenuName;
    private DateTime _menuEnteredAt;
    private string _activeScenario;

    [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]
    private static void Bootstrap()
    {
        if (_instance != null) return;

        var go = new GameObject("ClickLogger");
        var logger = go.AddComponent<ClickLogger>();
        DontDestroyOnLoad(go);

        // The demo logs nothing: with no _instance every static Log call is a no-op.
        if (!TestGroups.IsDemo) _instance = logger;
    }

    private void Awake()
    {
        _sessionId = Guid.NewGuid().ToString();
        StartCoroutine(BootstrapUsernamePrompt());

        // The demo (?group=demo) asks no username and starts no session;
        // disabled, it caches no clicks either.
        if (TestGroups.IsDemo)
        {
            enabled = false;
            return;
        }

        LogOutbox_Init(WorkerUrl + "/log/batch");
        SceneManager.sceneLoaded += OnSceneLoaded;
        StartCoroutine(EnterInitialMenuNextFrame());
        StartCoroutine(FlushPeriodically());
    }

    // Redundancy for the menu-load flush: realtime, so a paused timeScale
    // can't stall it.
    private IEnumerator FlushPeriodically()
    {
        var wait = new WaitForSecondsRealtime(30f);
        while (true)
        {
            yield return wait;
            FlushBatch();
        }
    }

    private void OnDestroy()
    {
        SceneManager.sceneLoaded -= OnSceneLoaded;
    }

    // Awake() runs during the BeforeSceneLoad bootstrap callback, which is
    // early enough that GetActiveScene() isn't guaranteed to report the real
    // first scene yet. Waiting a frame guarantees it has settled.
    private IEnumerator EnterInitialMenuNextFrame()
    {
        yield return null;
        EnterMenu(SceneManager.GetActiveScene().name);
    }

    private void OnApplicationQuit()
    {
        ExitMenu();
        FlushBatch();
    }

    // Called by LogOutbox.jslib when the page is hidden or closing (WebGL
    // never calls OnApplicationPause or OnApplicationQuit for that), so the
    // current screen's time and anything unsent leave with its beacon. The
    // visit is split rather than ended: a hidden tab can come back.
    private void FlushForPageHide()
    {
        string menu = _currentMenuName;
        ExitMenu();
        if (menu != null)
        {
            _currentMenuName = menu;
            _menuEnteredAt = DateTime.UtcNow;
        }
        FlushBatch();
    }

    private IEnumerator BootstrapUsernamePrompt()
    {
        // Wait for the current scene's own EventSystem to exist (we
        // bootstrap BeforeSceneLoad, so at frame 0 none has loaded yet) so
        // the prompt doesn't create a second, conflicting EventSystem.
        for (int i = 0; i < 10 && EventSystem.current == null; i++)
        {
            yield return null;
        }

        // Not over the title screen's intro (Feature.MenuIntro).
        while (MenuIntro.Playing) yield return null;

        if (TestGroups.IsDemo)
        {
            ShowGraphicsNotice();
            yield break;
        }

        string savedUsername = PlayerPrefs.GetString("LastUsername", "");
        UsernamePromptUI.Show(savedUsername, username =>
        {
            _username = username;
            if (!string.IsNullOrEmpty(username))
            {
                PlayerPrefs.SetString("LastUsername", username);
                PlayerPrefs.Save();
            }
            StartCoroutine(StartSession());
            ShowGraphicsNotice();
        });
    }

    private static void ShowGraphicsNotice()
    {
        if (TestGroups.IsEnabled(Feature.SlowGraphicsNotice) && GraphicsNotice.SoftwareRendering)
            GraphicsNotice.Show();
    }

    private IEnumerator StartSession()
    {
        string json = JsonUtility.ToJson(new SessionStartPayload
        {
            sessionId = _sessionId,
            username = _username,
            testGroup = TestGroups.CurrentGroup,
            features = TestGroups.EnabledFeaturesString(),
        });

        // Retried until it lands (the insert ignores repeats): a batch sent
        // for a session row that was never written fails the FK and is lost.
        for (float wait = 2f; ; wait = Mathf.Min(wait * 2f, 30f))
        {
            bool ok = false;
            yield return Worker.Post(WorkerUrl + "/session/start", json, r => ok = r != null, timeoutSeconds: 10);
            if (ok) break;
            yield return new WaitForSecondsRealtime(wait);
        }

        _sessionReady = true;
        // Send anything that piled up (e.g. clicks during the username
        // prompt) instead of waiting for the next menu load.
        FlushBatch();
    }

    private void Update()
    {
        if (Input.GetMouseButtonDown(0))
        {
            LogClick(Input.mousePosition);
        }
        else if (Input.touchCount > 0 && Input.GetTouch(0).phase == TouchPhase.Began)
        {
            LogClick(Input.GetTouch(0).position);
        }
    }

    // -------------------- SCENE / MENU TIMING --------------------

    private void OnSceneLoaded(Scene scene, LoadSceneMode mode)
    {
        // An added scene (the synopsis laid over GameScene) is part of the
        // screen that loaded it.
        if (mode == LoadSceneMode.Additive) return;
        SwitchMenu(ScreenSceneName(scene));
    }

    // GameScene counts as "introduction" while its synopsis shows, as the
    // separate intro screen did (SynopsisTransition).
    private static string ScreenSceneName(Scene scene)
    {
        if (GradingTransition.ShowsGrading(scene)) return "GradingScene";
        return SynopsisTransition.ShowsSynopsis(scene) ? "IntroductionScene" : scene.name;
    }

    // For a screen that changes without a scene load: the synopsis giving
    // way to the response screen.
    public static void SwitchScreen(string sceneName)
    {
        if (_instance != null) _instance.SwitchMenu(sceneName);
    }

    private void SwitchMenu(string sceneName)
    {
        ExitMenu();
        EnterMenu(sceneName);

        // Every menu load is the flush point: whatever was cached during the
        // menu that just ended (clicks, responses, card events, and the
        // duration row ExitMenu just added) goes out as a single request.
        FlushBatch();
    }

    private void EnterMenu(string sceneName)
    {
        _currentMenuName = SceneToMenuName.TryGetValue(sceneName, out string menuName) ? menuName : sceneName;
        _menuEnteredAt = DateTime.UtcNow;
    }

    private void ExitMenu()
    {
        if (_currentMenuName == null) return;

        long durationMs = (long)(DateTime.UtcNow - _menuEnteredAt).TotalMilliseconds;

        // "respond" is the only menu tied to a specific scenario. GameManager
        // hands it to us directly via SetActiveScenario as soon as it's known,
        // so this is correct regardless of how the player leaves GameScene
        // (Submit, Save & Exit, etc.) rather than only on a successful submit.
        string scenario = _currentMenuName == "respond" ? _activeScenario : null;

        _pendingMenuDurations.Add(new MenuDurationPayload
        {
            sessionId = _sessionId,
            timestamp = DateTime.UtcNow.ToString("o"),
            menuName = _currentMenuName,
            durationMs = durationMs,
            scenario = scenario,
        });

        _currentMenuName = null;
    }

    // -------------------- PUBLIC LOGGING API --------------------

    // Tells the logger which scenario the "respond" screen is currently
    // showing, so a menu-duration row logged for it is correct no matter
    // how the player leaves (submit, save & exit, etc).
    public static void SetActiveScenario(string scenario)
    {
        if (_instance == null) return;
        _instance._activeScenario = scenario;
    }

    // score: the numeric grade Brainy gave (0-100), when kind is
    // "grading_feedback". Pass -1 (the default) when there's no score to
    // report, e.g. for hints/concept help, or when grading text didn't
    // parse to a number.
    public static void LogAiResponse(string kind, string scenario, string content, int score = -1)
    {
        if (_instance == null) return;

        _instance._pendingAiResponses.Add(new AiResponsePayload
        {
            sessionId = _instance._sessionId,
            timestamp = DateTime.UtcNow.ToString("o"),
            kind = kind,
            scenario = scenario,
            content = content,
            score = score,
        });
    }

    public static void LogUserResponse(string scenario, string response)
    {
        if (_instance == null) return;

        _instance._pendingUserResponses.Add(new UserResponsePayload
        {
            sessionId = _instance._sessionId,
            timestamp = DateTime.UtcNow.ToString("o"),
            scenario = scenario,
            response = response,
        });
    }

    // elapsedMs: how long the previous card set was up before this one
    // replaced it. Pass -1 for the initial deal (nothing to measure yet).
    public static void LogCardEvent(string scenario, string eventType, List<string> cards, long elapsedMs)
    {
        if (_instance == null) return;

        _instance._pendingCardEvents.Add(new CardEventPayload
        {
            sessionId = _instance._sessionId,
            timestamp = DateTime.UtcNow.ToString("o"),
            scenario = scenario,
            eventType = eventType,
            cards = cards != null ? string.Join("|", cards) : "",
            elapsedMs = elapsedMs,
        });
    }

    // -------------------- CLICK LOGGING --------------------

    private void LogClick(Vector2 screenPosition)
    {
        _pendingClicks.Add(new ClickLogPayload
        {
            sessionId = _sessionId,
            timestamp = DateTime.UtcNow.ToString("o"),
            objectName = ResolveClickedObjectName(screenPosition),
        });
    }

    // Walks up from the raycast hit to the nearest Button/Toggle/CardBehavior
    // so a click anywhere on a card or button resolves to its real editor
    // name (e.g. "Card1", "RefreshCardsButton") instead of a child label's.
    private string ResolveClickedObjectName(Vector2 screenPosition)
    {
        if (EventSystem.current == null) return null;

        var pointerData = new PointerEventData(EventSystem.current) { position = screenPosition };
        var results = new List<RaycastResult>();
        EventSystem.current.RaycastAll(pointerData, results);

        if (results.Count == 0) return null;

        for (Transform t = results[0].gameObject.transform; t != null; t = t.parent)
        {
            if (t.GetComponent<Button>() != null ||
                t.GetComponent<Toggle>() != null ||
                t.GetComponent<CardBehavior>() != null)
            {
                return t.name;
            }
        }

        return results[0].gameObject.name;
    }

    // -------------------- TRANSPORT --------------------

    // Sends everything cached so far as one request and clears the pending
    // lists. A no-op until the session is ready (nothing is dropped -- it
    // just keeps accumulating for the next call) and when there's nothing
    // new to report.
    private void FlushBatch()
    {
        if (!_sessionReady) return;

        if (_pendingClicks.Count == 0 && _pendingAiResponses.Count == 0 &&
            _pendingUserResponses.Count == 0 && _pendingCardEvents.Count == 0 &&
            _pendingMenuDurations.Count == 0)
        {
            return;
        }

        string batchId = Guid.NewGuid().ToString();
        var batch = new LogBatchPayload
        {
            batchId = batchId,
            clicks = _pendingClicks.ToArray(),
            aiResponses = _pendingAiResponses.ToArray(),
            userResponses = _pendingUserResponses.ToArray(),
            cardEvents = _pendingCardEvents.ToArray(),
            menuDurations = _pendingMenuDurations.ToArray(),
        };

        string json = JsonUtility.ToJson(batch);
        LogOutbox_Add(batchId, json);
        StartCoroutine(PostBatch(batchId, json));

        _pendingClicks.Clear();
        _pendingAiResponses.Clear();
        _pendingUserResponses.Clear();
        _pendingCardEvents.Clear();
        _pendingMenuDurations.Clear();
    }

    // Resent until the worker answers: a single try lost whole batches (a
    // response, its screen time and clicks) to a dropped request in the fall
    // 2026 study. The worker skips a batchId it already saved, so a resend
    // after a lost reply doesn't double the rows. Until then the page holds a
    // copy (LogOutbox.jslib) to beacon if it closes first.
    private IEnumerator PostBatch(string batchId, string json)
    {
        for (float wait = 2f; ; wait = Mathf.Min(wait * 2f, 30f))
        {
            bool ok = false;
            yield return Worker.Post(WorkerUrl + "/log/batch", json, r => ok = r != null, timeoutSeconds: 30);
            if (ok)
            {
                LogOutbox_Ack(batchId);
                yield break;
            }
            yield return new WaitForSecondsRealtime(wait);
        }
    }

#if UNITY_WEBGL && !UNITY_EDITOR
    [DllImport("__Internal")] private static extern void LogOutbox_Init(string url);
    [DllImport("__Internal")] private static extern void LogOutbox_Add(string batchId, string json);
    [DllImport("__Internal")] private static extern void LogOutbox_Ack(string batchId);
#else
    private static void LogOutbox_Init(string url) { }
    private static void LogOutbox_Add(string batchId, string json) { }
    private static void LogOutbox_Ack(string batchId) { }
#endif

    [Serializable]
    private class SessionStartPayload
    {
        public string sessionId;
        public string username;
        public int testGroup;
        public string features;
    }

    [Serializable]
    private class ClickLogPayload
    {
        public string sessionId;
        public string timestamp;
        public string objectName;
    }

    [Serializable]
    private class AiResponsePayload
    {
        public string sessionId;
        public string timestamp;
        public string kind;
        public string scenario;
        public string content;
        public int score;
    }

    [Serializable]
    private class UserResponsePayload
    {
        public string sessionId;
        public string timestamp;
        public string scenario;
        public string response;
    }

    [Serializable]
    private class CardEventPayload
    {
        public string sessionId;
        public string timestamp;
        public string scenario;
        public string eventType;
        public string cards;
        public long elapsedMs;
    }

    [Serializable]
    private class MenuDurationPayload
    {
        public string sessionId;
        public string timestamp;
        public string menuName;
        public long durationMs;
        public string scenario;
    }

    [Serializable]
    private class LogBatchPayload
    {
        public string batchId;
        public ClickLogPayload[] clicks;
        public AiResponsePayload[] aiResponses;
        public UserResponsePayload[] userResponses;
        public CardEventPayload[] cardEvents;
        public MenuDurationPayload[] menuDurations;
    }
}
