use std::collections::VecDeque;

pub fn solve_maze(
    maze: Vec<Vec<char>>,
    start: (usize, usize),
    end: (usize, usize),
) -> Vec<(usize, usize)> {
    let rows = maze.len();
    if rows == 0 {
        return Vec::new();
    }
    let cols = maze[0].len();
    if cols == 0 {
        return Vec::new();
    }

    if start.0 >= rows || start.1 >= cols || end.0 >= rows || end.1 >= cols {
        return Vec::new();
    }
    if maze[start.0][start.1] == '#' || maze[end.0][end.1] == '#' {
        return Vec::new();
    }
    if start == end {
        return vec![start];
    }

    let mut visited = vec![vec![false; cols]; rows];
    let mut parent: Vec<Vec<Option<(usize, usize)>>> = vec![vec![None; cols]; rows];
    let mut queue = VecDeque::new();

    visited[start.0][start.1] = true;
    queue.push_back(start);

    let dirs: [(isize, isize); 4] = [(-1, 0), (1, 0), (0, -1), (0, 1)];
    let mut found = false;

    while let Some((r, c)) = queue.pop_front() {
        if (r, c) == end {
            found = true;
            break;
        }

        for (dr, dc) in dirs {
            let nr = r as isize + dr;
            let nc = c as isize + dc;
            if nr >= 0 && nr < rows as isize && nc >= 0 && nc < cols as isize {
                let (nr, nc) = (nr as usize, nc as usize);
                if !visited[nr][nc] && maze[nr][nc] != '#' {
                    visited[nr][nc] = true;
                    parent[nr][nc] = Some((r, c));
                    queue.push_back((nr, nc));
                }
            }
        }
    }

    if !found {
        return Vec::new();
    }

    let mut path = Vec::new();
    let mut curr = Some(end);
    while let Some(pos) = curr {
        path.push(pos);
        if pos == start {
            break;
        }
        curr = parent[pos.0][pos.1];
    }
    path.reverse();
    path
}
