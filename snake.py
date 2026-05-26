import curses
import random
import sys

SPEED_INIT = 150
SPEED_MIN = 55
SPEED_STEP = 6

HEAD = "█"
BODY = "▓"
FOOD = "●"


def draw_border(win, h, w):
    win.attron(curses.color_pair(4))
    win.addch(0, 0, "┌")
    win.addch(0, w - 1, "┐")
    win.addch(h - 1, 0, "└")
    try:
        win.addch(h - 1, w - 1, "┘")
    except curses.error:
        pass
    for x in range(1, w - 1):
        win.addch(0, x, "─")
        win.addch(h - 1, x, "─")
    for y in range(1, h - 1):
        win.addch(y, 0, "│")
        win.addch(y, w - 1, "│")
    win.attroff(curses.color_pair(4))


def spawn_food(snake, h, w):
    while True:
        pos = (random.randint(1, h - 2), random.randint(1, w - 2))
        if pos not in snake:
            return pos


def start_screen(stdscr):
    stdscr.clear()
    h, w = stdscr.getmaxyx()
    lines = [
        "╔══════════════════════════════╗",
        "║       SNAKE  ASCII  🐍       ║",
        "╚══════════════════════════════╝",
        "",
        "  ↑ ↓ ← →   Mover",
        "  Q          Sair",
        "",
        "  Coma a comida ● para crescer.",
        "  Não bata nas paredes nem em",
        "  si mesmo — ou é game over!",
        "",
        "  [ Pressione qualquer tecla ]",
    ]
    start_y = h // 2 - len(lines) // 2
    for i, line in enumerate(lines):
        x = max(0, w // 2 - len(line) // 2)
        if i == 1:
            stdscr.attron(curses.color_pair(1) | curses.A_BOLD)
            stdscr.addstr(start_y + i, x, line)
            stdscr.attroff(curses.color_pair(1) | curses.A_BOLD)
        elif i == 0 or i == 2:
            stdscr.attron(curses.color_pair(4))
            stdscr.addstr(start_y + i, x, line)
            stdscr.attroff(curses.color_pair(4))
        else:
            stdscr.attron(curses.color_pair(3))
            stdscr.addstr(start_y + i, x, line)
            stdscr.attroff(curses.color_pair(3))
    stdscr.refresh()
    stdscr.nodelay(False)
    stdscr.getch()


def game_over_screen(stdscr, score, h, w):
    stdscr.clear()
    lines = [
        "╔══════════════════════════╗",
        "║        GAME  OVER        ║",
        "╚══════════════════════════╝",
        "",
        f"   Pontuação final: {score}",
        "",
        "  [ Pressione Q para sair  ]",
        "  [ Pressione R para jogar ]",
    ]
    start_y = h // 2 - len(lines) // 2
    for i, line in enumerate(lines):
        x = max(0, w // 2 - len(line) // 2)
        if i == 1:
            stdscr.attron(curses.color_pair(2) | curses.A_BOLD)
            stdscr.addstr(start_y + i, x, line)
            stdscr.attroff(curses.color_pair(2) | curses.A_BOLD)
        elif i == 0 or i == 2:
            stdscr.attron(curses.color_pair(4))
            stdscr.addstr(start_y + i, x, line)
            stdscr.attroff(curses.color_pair(4))
        elif i == 4:
            stdscr.attron(curses.color_pair(3) | curses.A_BOLD)
            stdscr.addstr(start_y + i, x, line)
            stdscr.attroff(curses.color_pair(3) | curses.A_BOLD)
        else:
            stdscr.attron(curses.color_pair(3))
            stdscr.addstr(start_y + i, x, line)
            stdscr.attroff(curses.color_pair(3))
    stdscr.refresh()
    stdscr.nodelay(False)
    while True:
        key = stdscr.getch()
        if key in (ord("q"), ord("Q")):
            return False
        if key in (ord("r"), ord("R")):
            return True


def play(stdscr):
    h, w = stdscr.getmaxyx()
    game_h = h - 3
    game_w = w

    mid_y, mid_x = game_h // 2, game_w // 4
    snake = [(mid_y, mid_x), (mid_y, mid_x - 1), (mid_y, mid_x - 2)]
    direction = curses.KEY_RIGHT
    food = spawn_food(snake, game_h, game_w)
    score = 0
    speed = SPEED_INIT
    stdscr.timeout(speed)

    while True:
        stdscr.clear()
        draw_border(stdscr, game_h, game_w)

        # Status bar
        level = max(1, (SPEED_INIT - speed) // SPEED_STEP + 1)
        bar = f" Pontos: {score}   Nível: {level}   [Q] Sair "
        stdscr.attron(curses.color_pair(3))
        stdscr.addstr(game_h + 1, 2, bar)
        stdscr.attroff(curses.color_pair(3))

        # Food
        stdscr.attron(curses.color_pair(2) | curses.A_BOLD)
        stdscr.addch(food[0], food[1], FOOD)
        stdscr.attroff(curses.color_pair(2) | curses.A_BOLD)

        # Snake
        stdscr.attron(curses.color_pair(1) | curses.A_BOLD)
        stdscr.addch(snake[0][0], snake[0][1], HEAD)
        stdscr.attroff(curses.color_pair(1) | curses.A_BOLD)
        stdscr.attron(curses.color_pair(1))
        for seg in snake[1:]:
            stdscr.addch(seg[0], seg[1], BODY)
        stdscr.attroff(curses.color_pair(1))

        stdscr.refresh()

        key = stdscr.getch()

        if key in (ord("q"), ord("Q")):
            return score, False

        # Direction — prevent 180° reversal
        if key == curses.KEY_UP and direction != curses.KEY_DOWN:
            direction = curses.KEY_UP
        elif key == curses.KEY_DOWN and direction != curses.KEY_UP:
            direction = curses.KEY_DOWN
        elif key == curses.KEY_LEFT and direction != curses.KEY_RIGHT:
            direction = curses.KEY_LEFT
        elif key == curses.KEY_RIGHT and direction != curses.KEY_LEFT:
            direction = curses.KEY_RIGHT

        hy, hx = snake[0]
        if direction == curses.KEY_UP:
            new_head = (hy - 1, hx)
        elif direction == curses.KEY_DOWN:
            new_head = (hy + 1, hx)
        elif direction == curses.KEY_LEFT:
            new_head = (hy, hx - 1)
        else:
            new_head = (hy, hx + 1)

        # Collision: walls
        if (new_head[0] <= 0 or new_head[0] >= game_h - 1
                or new_head[1] <= 0 or new_head[1] >= game_w - 1):
            return score, True

        # Collision: self
        if new_head in snake:
            return score, True

        snake.insert(0, new_head)

        if new_head == food:
            score += 10
            speed = max(SPEED_MIN, speed - SPEED_STEP)
            stdscr.timeout(speed)
            food = spawn_food(snake, game_h, game_w)
        else:
            snake.pop()


def main(stdscr):
    curses.curs_set(0)
    curses.start_color()
    curses.use_default_colors()
    curses.init_pair(1, curses.COLOR_GREEN, -1)
    curses.init_pair(2, curses.COLOR_RED, -1)
    curses.init_pair(3, curses.COLOR_YELLOW, -1)
    curses.init_pair(4, curses.COLOR_WHITE, -1)

    h, w = stdscr.getmaxyx()
    if h < 20 or w < 40:
        stdscr.addstr(0, 0, "Terminal muito pequeno! Redimensione para pelo menos 40x20.")
        stdscr.refresh()
        stdscr.nodelay(False)
        stdscr.getch()
        return

    start_screen(stdscr)

    while True:
        score, died = play(stdscr)
        if not died:
            break
        h, w = stdscr.getmaxyx()
        play_again = game_over_screen(stdscr, score, h, w)
        if not play_again:
            break


if __name__ == "__main__":
    try:
        curses.wrapper(main)
    except KeyboardInterrupt:
        pass
    print("Até a próxima! 🐍")
