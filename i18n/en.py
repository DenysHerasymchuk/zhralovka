DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
SHORT_DAYS = ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")
MONTHS = ("January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December")

TEXTS = {
    # Keyboards
    "btn_today": "🍽 Today",
    "btn_week": "📅 This week",
    "btn_prev_day": "⬅️ Previous day",
    "btn_next_day": "Next day ➡️",
    "btn_show_prices": "💶 Show prices",
    "btn_hide_prices": "💶 Hide prices",
    "btn_settings": "⚙️ Settings",
    "btn_change_campus": "📍 Change campus",
    "btn_change_lang": "🌐 Language",
    "btn_daily_on": "🔔 Send me the menu daily",
    "btn_daily_off": "🔕 Stop the daily menu",
    "btn_change_time": "⏰ Change time",
    "btn_change_days": "📅 Change days",
    "btn_ghost_on": "👻 Delete each menu at midnight",
    "btn_ghost_off": "👻 Stop deleting menus",
    "btn_daily_full": "📋 Send the full menu",
    "btn_daily_short": "✂️ Send a short menu",
    "btn_done": "✅ Done",
    "placeholder": "Hungry?",

    # Onboarding
    "welcome": (
        "<b>Hi {name} 👋</b>\n"
        "I read the Thomas More cafeteria menu for you, so you don't have to "
        "walk over just to look at the board.\n\n"
        "<blockquote>🍽 <b>Today</b>  what's cooking right now\n"
        "📅 <b>This week</b>  Monday to Friday\n"
        "⚙️ <b>Settings</b>  campus and language</blockquote>"
    ),
    "welcome_back": "📍 Your campus is <b>{campus}</b>. Tap 🍽 Today to see what's for lunch.",
    "pick_campus": "📍 <b>Pick your campus</b>\nI'll remember it. You can change it any time in ⚙️ Settings.",

    # Settings
    "settings": (
        "{header}\n\n"
        "<blockquote>📍 Campus: <b>{campus}</b>\n"
        "🌐 Language: <b>{language}</b>\n"
        "💶 Prices in menus: <b>{prices}</b>\n"
        "🔔 Daily menu: <b>{daily}</b></blockquote>"
    ),
    "no_campus": "not picked yet",
    "daily_on": "on",
    "daily_off": "off",
    "campus_saved": "✅ <b>Campus set to {campus}</b>\nTap 🍽 Today to see what's for lunch.",
    "pick_lang": "🌐 <b>Choose your language</b>",
    "lang_saved": "✅ Language: English",
    "subscribed": (
        "🔔 <b>Daily menu on</b>\n"
        "I'll send you the menu at {time}. Change the time and days in ⚙️ Settings, "
        "or send /subscribe again to stop."
    ),
    "unsubscribed": "🔕 <b>Daily menu off</b>\nSend /subscribe to turn it back on.",
    "ask_time": "⏰ <b>When should I send it?</b>\nSend me a time, e.g. 10:45.",
    "bad_time": "🤔 That's not a time, so I kept the old one. Tap ⏰ Change time in ⚙️ Settings to try again, e.g. 10:45.",
    "time_saved": "✅ <b>Daily menu at {time}</b>",
    "time_cancelled": "OK, the time stays the same.",
    "pick_days": "📅 <b>Which days?</b>\nTap a day to turn it on or off.",
    "need_a_day": "Pick at least one day. To stop the daily menu, use 🔕 in Settings.",
    "ghost_on_hint": "👻 Ghost mode on: each daily menu disappears at midnight.",
    "ghost_short": "ghost mode",
    "daily_short": "short",

    # Menu
    "weekend": (
        "😴 <b>Closed for the weekend</b>\n"
        "It's {day}, so the kitchen is off. 📅 This week still shows the latest menu."
    ),
    "no_menu": (
        "🗒 <b>No menu yet</b>\n"
        "{campus} hasn't published this week's menu. Check back later, or switch campus in ⚙️ Settings."
    ),
    "no_dishes": "<i>Nothing is listed for {day}. Probably a day off.</i>",


    # Errors
    "unavailable": (
        "⚠️ <b>Menu unavailable</b>\n"
        "I can't reach the menu service right now. Give it a minute and try again."
    ),
    "unknown": "🤔 I only know about food. Use the buttons below, or send /help.",

    # Help and command menu
    "help": (
        "❓ <b>What I can do</b>\n\n"
        "<blockquote>/today or /menu  today's menu\n"
        "/shortm  just today's hot meal\n"
        "/week  flip through Monday to Friday\n"
        "/prices  cafeteria prices\n"
        "/subscribe  get the menu every weekday morning\n"
        "/settings  campus, language, prices, daily menu\n"
        "/groups  settings of groups you manage\n"
        "/campus  change your campus\n"
        "/clear  remove the buttons at the bottom\n"
        "/language  change language</blockquote>\n"
        "Menus come straight from the Thomas More kitchens. If something "
        "looks off, blame the kitchen."
    ),
    "cmd_today": "Today's menu",
    "cmd_week": "This week's menu",
    "cmd_prices": "Cafeteria prices",
    "cmd_subscribe": "Daily menu on/off",
    "cmd_campus": "Change campus",
    "cmd_language": "Change language",
    "cmd_help": "What this bot can do",
    "cmd_start": "Start over",
    "campus_saved_group": "✅ <b>Campus set to {campus}</b>\nSend /today to see what's for lunch.",
    "cmd_settings": "Campus, language, daily menu",
    "admins_only": "🔒 Only group admins can change this.",
    "welcome_group": "<b>Hi everyone 👋</b>\nI post the Thomas More cafeteria menu right here.\n\n<blockquote>/today  today's menu\n/week  Monday to Friday\n/prices  cafeteria prices</blockquote>\nAdmins can set the campus and a daily menu in /settings.",
    "welcome_back_group": "📍 This group's campus is <b>{campus}</b>. Send /today to see what's for lunch.",
    "pick_campus_group": "📍 <b>Pick this group's campus</b>\nAn admin can change it later in /settings.",
    "subscribed_group": "🔔 <b>Daily menu on</b>\nI'll post the menu here at {time}. Admins can change the time and days in /settings, or send /subscribe again to stop.",
    "ask_time_group": "⏰ <b>When should I post it?</b>\n{name}, reply to this message with a time, e.g. 10:45.",
    "menu_cleared": "🧹 <b>Menu cleared</b>\nThe buttons are gone. Send /start to bring them back.",
    "menu_cleared_group": "🧹 <b>Menu cleared</b>\nAny leftover buttons are gone for everyone here.",
    "cmd_clear": "Remove the bottom menu",
    "no_hot_meal": "🤷 No hot meal listed.",
    "cmd_shortm": "Today's hot meal, short",
    "command_admins_only": "🔒 Only admins can use /{command} here.",
    "btn_command_access": "🔐 Command access",
    "command_access": "🔐 <b>Command access</b>\nTap a command to choose who can use it in this group.",
    "access_everyone": "👥 Everyone",
    "access_admins": "🛡 Admins only",
    "settings_header": "⚙️ <b>Settings</b>",
    "settings_header_group": "⚙️ Settings · <b>{title}</b>",
    "btn_my_groups": "👥 My groups",
    "btn_back_my_groups": "⬅️ My groups",
    "btn_back_settings": "⬅️ Settings",
    "my_groups": "👥 <b>My groups</b>\nGroups where you're an admin. Tap one to change its settings right here; nothing gets posted in the group.",
    "my_groups_empty": "👥 <b>My groups</b>\nNo groups yet. Open /settings once in a group where you're an admin, or add me to a group where you're an admin, and it shows up here. If you post as the group anonymously, I can't tell it's you: turn anonymity off for that one /settings.",
    "pick_lang_group": "🌐 <b>Choose the language for {title}</b>",
    "ask_time_remote": "⏰ <b>When should I post it in {title}?</b>\nSend me a time, e.g. 10:45.",
    "time_saved_remote": "✅ <b>Daily menu in {title} at {time}</b>",
    "group_gone": "🚫 I can't reach that group any more, so I took it off your list.",
    "group_moved": "🔄 That group became a supergroup. Open 👥 My groups again to manage it.",
    "group_unreachable": "⚠️ Telegram didn't answer. Try again in a minute.",
    "cmd_groups": "Manage your groups from here",
    "pick_campus_remote": "📍 <b>Pick the campus for {title}</b>",
}
