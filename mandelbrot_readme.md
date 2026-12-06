# Mandelbrot Set Parallelization

This repository contains four C++/CUDA implementations for generating the Mandelbrot set fractal at **1200 × 1200 resolution** (`MAX_ITER = 1000`, complex plane domain $\text{Re}(c) \in [-2.0, 1.0]$, $\text{Im}(c) \in [-1.5, 1.5]$) across sequential, shared-memory, distributed-memory, and heterogeneous GPU architectures.

## File Structure

* `mandelbrot_seq.cpp` — Sequential C++ baseline implementation (outputs `mandelbrot_seq.ppm`)

* `mandelbrot_omp.cpp` — Shared-memory parallel implementation using OpenMP with `schedule(dynamic)` (outputs `mandelbrot_omp.ppm`)

* `mandelbrot_mpi.cpp` — Distributed-memory SPMD implementation using Microsoft MPI and `MPI_Gather` (outputs `mandelbrot_mpi.ppm`)

* `mandelbrot_cuda.cu` — Heterogeneous GPU implementation using CUDA with `16 × 16` thread blocks (outputs `mandelbrot_cuda.ppm`)

## Prerequisites & Test Environment

* **Operating System:** Windows 11 (64-bit)

* **C++ Compiler:** Microsoft Visual C++ (`cl.exe` via Developer Command Prompt for VS)

* **MPI Toolkit:** Microsoft MPI (MS-MPI SDK & Runtime)

* **GPU Toolkit:** NVIDIA CUDA Toolkit 12.6 (`nvcc`) with CUDA-capable GPU (tested on NVIDIA Quadro P520, Compute Capability `sm_61`)

## Compilation Commands

Open the **x64 Native Tools Command Prompt for VS** in the project directory and run:

### 1. Sequential Baseline

```
cl /O2 /EHsc mandelbrot_seq.cpp

```

### 2. OpenMP (Shared-Memory)

```
cl /O2 /openmp /EHsc mandelbrot_omp.cpp

```

### 3. MPI (Distributed-Memory)

```
cl /O2 /EHsc /I"%MSMPI_INC%" mandelbrot_mpi.cpp /link /LIBPATH:"%MSMPI_LIB64%" msmpi.lib

```

### 4. CUDA (GPU Acceleration)

```
nvcc -O3 -arch=sm_61 mandelbrot_cuda.cu -o mandelbrot_cuda.exe

```

*(Note: Adjust `-arch=sm_61` if compiling on a GPU with a different compute capability.)*

## Execution Commands

### 1. Sequential Baseline

```
mandelbrot_seq.exe

```

### 2. OpenMP (2, 4, 8, or 16 Threads)

```
set OMP_NUM_THREADS=16
mandelbrot_omp.exe

```

### 3. MPI (2, 4, or 8 Processes)

```
mpiexec -n 8 mandelbrot_mpi.exe

```

*(Note: Image height `1200` must be evenly divisible by the number of processes.)*

### 4. CUDA (GPU)

```
mandelbrot_cuda.exe

```

## Output Verification

Each executable outputs execution time, memory footprint metrics, and a binary **Portable Pixmap (`.ppm`)** image (`1200 × 1200`, 24-bit RGB). All four `.ppm` outputs produce identical pixel values across the entire grid.