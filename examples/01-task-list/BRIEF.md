# Brief: tasks, a tiny command-line task list

This is a deliberately small, generic brief used by the example. All data is placeholder data.

## Goal

A single-user command-line tool, `tasks`, that keeps a personal to-do list in a local file.

## What it must do

- `tasks add "<title>"` adds an open task and prints its number.
- `tasks list` prints all tasks, open ones first, with their number and status.
- `tasks done <number>` marks a task as done.
- `tasks rm <number>` removes a task.

## Constraints

- One executable, no server, no network access.
- Data lives in one JSON file in the user's home directory (path overridable with an environment variable).
- Runs on Linux and macOS.
- A list of up to 1,000 tasks must load and print in under 100 ms.

## Out of scope

Sync, multiple users, due dates, priorities, and any user interface other than the command line.

## Example data

Titles such as "write the weekly summary" or "water the plants". No real people, companies or accounts are involved.
