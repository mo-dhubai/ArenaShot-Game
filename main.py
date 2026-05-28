import sys, time, pygame
from lobby import (Lobby, MODE_IDLE, MODE_HOST, MODE_BROWSE, MIN_PLAYERS, MAX_PLAYERS, DISCOVERY_PORT)
from game import Game


LOBBY_W, LOBBY_H = 700, 500
LOBBY_FBS = 30

BG_COLOR     = (24, 24, 32)
TEXT_COLOR   = (255, 255, 255)
DIM_COLOR    = (140, 140, 160)
BUTTON_COLOR = (90, 140, 220)
HOVER_COLOR  = (60, 100, 170)
OK_COLOR     = (90, 200, 120)

def draw_button(surface, rect, label, font, mouse_pos, enabled=True):
    hover = enabled and rect.collidepoint(mouse_pos)
    if not enabled:
        color = (60, 60, 75)
    elif hover:
        color = HOVER_COLOR
    else:
        color = BUTTON_COLOR
    pygame.draw.rect(surface, color, rect, border_radius=6)
    text = font.render(label, True, TEXT_COLOR)
    surface.blit(text, text.get_rect(center=rect.center))
    return hover # return True when the mouse is over it

def run_lobby(my_name, discovery_port):
    pygame.init()
    screen = pygame.display.set_mode((LOBBY_W, LOBBY_H))
    pygame.display.set_caption(f"ArenaShot Lobby - {my_name}")
    clock = pygame.time.Clock() # create clock for frame rate limiting
    font_big = pygame.font.SysFont("Arial", 22)
    font_md     = pygame.font.SysFont("Arial", 16)
    font_sm  = pygame.font.SysFont("Arial", 13)

    lobby = Lobby(my_name, discovery_port)
    print(f"My player ID: {lobby.my_id} ({lobby.my_id:08x})") # 08x: hex format

    running = True
    while running:
        clock.tick(LOBBY_FBS)
        now = time.time()
        lobby.tick(now)

        mouse_pos = pygame.mouse.get_pos()
        click_this_frame = False
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
                lobby.stop()
                pygame.quit()
                sys.exit(0)
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    running = False
                    lobby.stop()
                    pygame.quit()
                    sys.exit(0)
                elif event.key == pygame.K_SPACE and lobby.mode == MODE_HOST:
                    if lobby.start_match():
                        print(f"MATCH STARTED at {lobby.start_time_ms}")
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1 : # Mouse button 1 (left click)
                click_this_frame = True

        # If MATCH_START arrived (browse side) or was sent (host side), exit.
        if lobby.match_started:
            print(f"MATCH STARTED at {lobby.start_time_ms}")
            print("Peers in match:")
            for player_id, info in lobby.peers.items():
                print(f"  {info['name']} (id={player_id}, addr={info['addr']})")
            running = False
            break

        # Render:
        screen.fill(BG_COLOR)
        if lobby.mode == MODE_IDLE:
            draw_idle_screen(screen, font_big, font_md, mouse_pos, click_this_frame, lobby)
        elif lobby.mode == MODE_HOST:
            draw_host_screen(screen, font_big, font_md, font_sm, mouse_pos, click_this_frame, lobby)
        elif lobby.mode == MODE_BROWSE:
            draw_browse_screen(screen, font_big, font_md, font_sm, mouse_pos, click_this_frame, lobby)
        pygame.display.flip()
    return lobby


def draw_idle_screen(screen, font_big, font_md, mouse_pos, click, lobby):
    title = font_big.render(f"ArenaShot - Hello, {lobby.my_name}!", True, TEXT_COLOR)
    screen.blit(title, (40, 40))
    sub = font_md.render("Pick a mode to begin.", True, DIM_COLOR)
    screen.blit(sub, (40, 75))

    host_btn   = pygame.Rect(40, 130, 280, 60)
    browse_btn = pygame.Rect(40, 210, 280, 60)
    quit_btn   = pygame.Rect(40, 290, 280, 60)

    if draw_button(screen, host_btn,   "HOST a match", font_md, mouse_pos) and click:
        # if the cursor hovering over the butten and the clicked
        lobby.start_hosting()
    if draw_button(screen, browse_btn, "BROWSE for hosts", font_md, mouse_pos) and click:
        lobby.start_browsing()
    if draw_button(screen, quit_btn,   "Quit", font_md, mouse_pos) and click:
        pygame.event.post(pygame.event.Event(pygame.QUIT))

def draw_host_screen(screen, font_big, font_md, font_sm, mouse_pos, click, lobby):
    title = font_big.render("HOSTING - waiting for players", True, TEXT_COLOR)
    screen.blit(title, (40, 30))

    info = font_sm.render(
        f"Lobby port {lobby.lobby_socket.bind_port}, game port {lobby.my_game_port}.  "
        f"Your name: {lobby.my_name}",
        True, DIM_COLOR)
    screen.blit(info, (40, 65))
    # Peer list
    label = font_md.render(f"Peers ({len(lobby.peers)}/{MAX_PLAYERS}):", True, TEXT_COLOR)
    screen.blit(label, (40, 100))
    y = 130
    for player_id, peer in lobby.peers.items():
        you_tag = " (you)" if player_id == lobby.my_id else ""
        line = font_md.render(f"  - {peer['name']}{you_tag}    addr={peer['addr']}", True, TEXT_COLOR)
        screen.blit(line, (40, y))
        y += 24

    # Start button
    can_start = len(lobby.peers) >= MIN_PLAYERS
    start_btn = pygame.Rect(40, LOBBY_H - 80, 280, 60)
    label = "Start match (SPACE)" if can_start else f"Need {MIN_PLAYERS}+ players"
    if draw_button(screen, start_btn, label, font_md, mouse_pos, enabled=can_start) and click:
        if can_start:
            lobby.start_match()

def draw_browse_screen(screen, font_big, font, font_sm, mouse_pos, click, lobby):
    title = font_big.render("BROWSING - looking for hosts", True, TEXT_COLOR)
    screen.blit(title, (40, 30))

    info = font_sm.render(
        f"Listening on UDP port {lobby.lobby_socket.bind_port}.  "
        f"Your name: {lobby.my_name}",
        True, DIM_COLOR)
    screen.blit(info, (40, 65))

    if not lobby.joined:
        label = font.render("Hosts found:", True, TEXT_COLOR)
        screen.blit(label, (40, 100))
        if not lobby.known_hosts:
            empty = font.render("  none yet - waiting for beacons ...!", True, DIM_COLOR)
            screen.blit(empty, (40, 130))

        y = 130
        for addr, info in lobby.known_hosts.items():
            row = pygame.Rect(40, y, LOBBY_W - 80, 32)
            hover = row.collidepoint(mouse_pos)
            color = HOVER_COLOR if hover else BUTTON_COLOR
            pygame.draw.rect(screen, color, row, border_radius=4)
            text = font.render(f"{info['name']:20s} @{addr[0]}:{addr[1]}", True, TEXT_COLOR) # 20s: characters wide and treated as a string
            screen.blit(text, (row.x + 12, row.y + 8))
            if hover and click:
                lobby.try_join(addr)

            y += 38
    else:
        # We're in the lobby now (joined a host).
        label = font.render(f"Joined! Peers ({len(lobby.peers)}/{MAX_PLAYERS}):", True, OK_COLOR)
        screen.blit(label, (40, 100))
        y = 130
        for player_id, peer in lobby.peers.items():
            you_tag = " (you)" if player_id == lobby.my_id else ""
            line = font.render(f"  - {peer['name']}{you_tag}", True, TEXT_COLOR)
            screen.blit(line, (40, y))
            y += 24
        wait = font.render("Waiting for host to start the match...", True, DIM_COLOR)
        screen.blit(wait, (40, y + 20))


def main(my_name, discovery_port):
    # Phase 1: lobby
    lobby = run_lobby(my_name, discovery_port)
    if not lobby.match_started:
        return

    # Phase 2: game
    lobby.lobby_socket.close()
    lobby.lobby_socket = None

    game = Game(my_id=lobby.my_id, peers=lobby.peers, game_socket=lobby.game_socket)
    game.run()

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: python3 main.py YourName [discovery_port]")
        sys.exit(1)
    name = sys.argv[1]
    port = int(sys.argv[2]) if len(sys.argv) >= 3 else DISCOVERY_PORT
    main(name, port)